import io

p = r"external/maa-arknights-ai-automation\skill\runtime\arknights_daily_runtime_v12.py"
s = io.open(p, encoding="utf-8").read()

i = s.find("def mode_orundum_rock_fallback")
j = s.find("\ndef ", i + 10)
body = s[i:j] if j > 0 else s[i:i + 8000]

print("function length:", len(body))
print("--- all lines mentioning 1-7 ---")
for n, line in enumerate(body.splitlines(), 1):
    if "1-7" in line:
        print(n, "|", line.strip()[:170])

print("--- classify ---")
in_doc = False
code_hits = 0
for n, line in enumerate(body.splitlines(), 1):
    st = line.strip()
    if '"""' in st or "'''" in st:
        in_doc = not in_doc
        continue
    if in_doc or st.startswith("#"):
        continue
    if "1-7" in line:
        code_hits += 1
        print("CODE:", n, "|", st[:170])
print("executable 1-7 references:", code_hits)
