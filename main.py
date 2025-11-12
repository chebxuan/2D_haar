from __future__ import annotations

from dataclasses import dataclass

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister

try:
    from qiskit.providers.aer import AerSimulator
except ImportError:
    from qiskit_aer import AerSimulator  # type: ignore

from c_qmsub_gate import build_c_qmsub_gate
from qmadd_gate import build_qmadd_gate
from qmsub_gate import build_qmsub_gate


@dataclass(frozen=True)
class ArithmeticParams:
    n: int = 4
    a: int = 7
    b: int = 2
    c: int = 5
    d: int = 1


def _load_value(qc: QuantumCircuit, register: QuantumRegister, value: int):
    bits = format(value, f"0{len(register)}b")[::-1]
    for idx, bit in enumerate(bits):
        if bit == "1":
            qc.x(register[idx])


def _reg_args(*registers: QuantumRegister):
    qubits = []
    for reg in registers:
        qubits.extend(list(reg))
    return qubits


def build_full_circuit(params: ArithmeticParams) -> QuantumCircuit:
    n = params.n
    reg_a = QuantumRegister(n, "a")
    reg_b = QuantumRegister(n, "b")
    reg_c = QuantumRegister(n, "c")
    reg_d = QuantumRegister(n, "d")
    result1 = QuantumRegister(n, "result1")
    result2 = QuantumRegister(n, "result2")
    comp_ab = QuantumRegister(1, "comp_ab")
    comp_cd = QuantumRegister(1, "comp_cd")
    comp_min = QuantumRegister(1, "comp_min")

    creg_d = ClassicalRegister(n, "c_reg_d")
    creg_r1 = ClassicalRegister(n, "c_result1")
    creg_r2 = ClassicalRegister(n, "c_result2")
    creg_a = ClassicalRegister(n, "c_reg_a")

    qc = QuantumCircuit(
        reg_a,
        reg_b,
        reg_c,
        reg_d,
        result1,
        result2,
        comp_ab,
        comp_cd,
        comp_min,
        creg_d,
        creg_r1,
        creg_r2,
        creg_a,
        name="ArithmeticPipeline",
    )

    _load_value(qc, reg_a, params.a)
    _load_value(qc, reg_b, params.b)
    _load_value(qc, reg_c, params.c)
    _load_value(qc, reg_d, params.d)

    qmadd = build_qmadd_gate(n)
    qmsub = build_qmsub_gate(n)
    c_qmsub = build_c_qmsub_gate(n)

    # Step 1: Compute (a-b) into a with comp_ab; (c-d) into c with comp_cd.
    qc.append(c_qmsub, [comp_ab[0], *list(reg_a), *list(reg_b)])
    qc.append(c_qmsub, [comp_cd[0], *list(reg_c), *list(reg_d)])

    # Step 2: result1 = (a-b) + (c-d)
    qc.append(qmadd, _reg_args(result1, reg_a))
    qc.append(qmadd, _reg_args(result1, reg_c))

    # Step 3: result2 = (a-b) - (c-d)
    qc.append(qmadd, _reg_args(result2, reg_a))
    qc.append(qmsub, _reg_args(result2, reg_c))

    # Step 4: Restore a and c (undo subtractions)
    qc.append(qmadd, _reg_args(reg_a, reg_b))
    qc.append(qmadd, _reg_args(reg_c, reg_d))

    # Step 5: Compute reg_a = (a+b) - (c+d)  （在最小值交换之前）
    qc.append(qmadd, _reg_args(reg_a, reg_b))
    qc.append(qmsub, _reg_args(reg_a, reg_c))
    qc.append(qmsub, _reg_args(reg_a, reg_d))

    # Step 6: Pairwise mins using cswap so that b←min(a,b), d←min(c,d)
    for i in range(n):
        qc.cswap(comp_ab[0], reg_a[i], reg_b[i])
    for i in range(n):
        qc.cswap(comp_cd[0], reg_c[i], reg_d[i])

    # Step 7: Compare b and d, then cswap so that d←min(b,d)
    qc.append(c_qmsub, [comp_min[0], *list(reg_b), *list(reg_d)])
    for i in range(n):
        qc.cswap(comp_min[0], reg_b[i], reg_d[i])
    # Optional: restore b by adding back d is unnecessary for final measure.

    # Measurements.
    qc.measure(reg_d, creg_d)
    qc.measure(result1, creg_r1)
    qc.measure(result2, creg_r2)
    qc.measure(reg_a, creg_a)

    return qc


def run_simulation(params: ArithmeticParams):
    circuit = build_full_circuit(params)
    decomposed_circuit = circuit.decompose(reps=10)
    simulator = AerSimulator(method="matrix_product_state")
    job = simulator.run(decomposed_circuit, shots=4096)
    counts = job.result().get_counts()
    return decomposed_circuit, counts


if __name__ == "__main__":
    params = ArithmeticParams()
    circuit, counts = run_simulation(params)
    print("Counts:", counts)

    # 提取出现频率最高的结果并按寄存器分段打印
    if isinstance(counts, dict) and counts:
        top_key = max(counts, key=counts.get)
        # Qiskit 默认把多个经典寄存器的位串以空格分段并从后到前拼接
        # 我们定义顺序：reg_a result2 result1 reg_d
        parts = top_key.split()
        # 尝试从右往左取 4 段；如果段数不为 4，则按位宽切片
        if len(parts) >= 4:
            # 假定 Qiskit 以添加顺序从左到右展示：creg_d, c_result1, c_result2, creg_a
            reg_d_bits = parts[0]
            result1_bits = parts[1]
            result2_bits = parts[2]
            reg_a_bits = parts[3]
        else:
            n = params.n
            compact = top_key.replace(" ", "")
            total = 4 * n
            compact = compact[-total:]
            reg_a_bits = compact[0:n]
            result2_bits = compact[n:2 * n]
            result1_bits = compact[2 * n:3 * n]
            reg_d_bits = compact[3 * n:4 * n]
        print("Top result (most frequent):")
        print("reg_d   =", reg_d_bits)
        print("result1 =", result1_bits)
        print("result2 =", result2_bits)
        print("reg_a   =", reg_a_bits)