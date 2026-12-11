"""Summarise match logs:  python3 report.py run1.jsonl [run2.jsonl ...]"""
import sys, json, os
from arena import summary, llr
for p in sys.argv[1:]:
    r = [json.loads(l) for l in open(p)]; s = summary(r)
    print(f"\n{os.path.basename(p)}: {s.get('games')} games"); 
    for k, v in s.items(): print(f"   {k:16s} {v}")
