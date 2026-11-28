"""Setpoint corruption vs inter-byte delay, raw pyserial, output OFF (never sends N).

Usage: python tools/hil/byte_pacing_probe.py PORT  - sends V0001..V0300 (<= 3 V), ends with V0000.
"""
import sys, time, re, random, serial
ser = serial.Serial(sys.argv[1], 115200, timeout=0.02)
ackre = re.compile(rb"(\d{4})A(\d{4})A")
def send(cmd, delay):
    data = cmd.encode() + b"\r\n"
    if delay == 0:
        ser.write(data); ser.flush(); return
    for ch in data:
        ser.write(bytes([ch])); ser.flush(); time.sleep(delay)
def ack(sec=0.7):
    end = time.monotonic() + sec; b = b""
    while time.monotonic() < end:
        b += ser.read(ser.in_waiting or 1)
        m = ackre.search(b)
        if m: return int(m.group(1))
    return None
ser.write(b"W\r\n"); time.sleep(0.5); ser.reset_input_buffer()
rnd = random.Random(11)
for delay in (0, 0.001, 0.002, 0.005):
    bad = []; miss = 0; N = 60
    for _ in range(N):
        n = rnd.randint(1, 300)
        ser.reset_input_buffer(); send(f"V{n:04d}", delay)
        a = ack()
        if a is None: miss += 1
        elif a != n: bad.append((n, a))
        time.sleep(0.3)
    print(f"inter-byte {delay*1000:.0f} ms: {N-len(bad)-miss}/{N} exact, corrupted {len(bad)} {bad}, no-ack {miss}", flush=True)
send("V0000", 0.005); print("final ack", ack())
ser.close()
