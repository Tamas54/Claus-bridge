"""ESETEK (Opus-prompt 15, az érintettség próbapadjának adata): a 20 valódi múltbeli jogszabályváltozás a helyi
hungary-law korpuszból (Tamas54/hungary-law, `main`; forrás: NJT) — CSAK OLVAS (git log / show / diff-tree).

    python3 -I probak/erintettseg/esetek_kinyer.py > probak/erintettseg/esetek_20.json

A választás (`VAL`): szerződésben és ügyben gyakran hivatkozott §-ok (Ptk. hatodik könyv, Mt., Fgytv., Áfa tv.), a
`law_events` fedte (Mt., Áfa) és nem fedte (Ptk., Fgytv.) törvényekből is, egy kikerült §-sal (Mt. 197. §). Esetenként:
az aktus és a §, a hatálybalépés napja, az előző állapot, a változás fajtája és nagysága (szó), az NJT-forrás, a
korpusz commitja és a változás szövege (törölt / beillesztett, rövidítve).
"""
import difflib, json, re, subprocess, sys
K = "/home/tamas1/jogi-tudasgraf/hungary-law"
ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "LC_ALL": "C", "TZ": "UTC", "PATH": "/usr/bin:/bin"}
def g(*a):
    return subprocess.run(["git", *a], cwd=K, capture_output=True, env=ENV, check=True).stdout.decode("utf-8", "replace")
def tr(msg): return dict(re.findall(r"^([A-Za-z-]+): (.*)$", msg, re.M))
VAL = [  # (aktus rövid neve, act_path, citation, provision, provision fájl, in_force)
 ("Ptk.", "tv/2013/5", "2013. évi V. törvény", "6:155. §", "6-0155.md", "2016-03-24"),
 ("Ptk.", "tv/2013/5", "2013. évi V. törvény", "6:159. §", "6-0159.md", "2022-01-01"),
 ("Ptk.", "tv/2013/5", "2013. évi V. törvény", "6:157. §", "6-0157.md", "2025-08-22"),
 ("Ptk.", "tv/2013/5", "2013. évi V. törvény", "6:216. §", "6-0216.md", "2025-01-15"),
 ("Ptk.", "tv/2013/5", "2013. évi V. törvény", "6:193. §", "6-0193.md", "2023-06-24"),
 ("Ptk.", "tv/2013/5", "2013. évi V. törvény", "6:254. §", "6-0254.md", "2018-07-01"),
 ("Ptk.", "tv/2013/5", "2013. évi V. törvény", "6:7. §", "6-0007.md", "2024-01-01"),
 ("Ptk.", "tv/2013/5", "2013. évi V. törvény", "6:88. §", "6-0088.md", "2026-09-27"),
 ("Mt.", "tv/2012/1", "2012. évi I. törvény", "55. §", "0055.md", "2025-01-01"),
 ("Mt.", "tv/2012/1", "2012. évi I. törvény", "46. §", "0046.md", "2023-01-01"),
 ("Mt.", "tv/2012/1", "2012. évi I. törvény", "64. §", "0064.md", "2023-01-01"),
 ("Mt.", "tv/2012/1", "2012. évi I. törvény", "66. §", "0066.md", "2020-01-01"),
 ("Mt.", "tv/2012/1", "2012. évi I. törvény", "204/A. §", "0204a.md", "2024-07-01"),
 ("Mt.", "tv/2012/1", "2012. évi I. törvény", "197. §", "0197.md", "2022-06-01"),
 ("Fgytv.", "tv/1997/155", "1997. évi CLV. törvény", "17/A. §", "0017a.md", "2025-07-23"),
 ("Fgytv.", "tv/1997/155", "1997. évi CLV. törvény", "18. §", "0018.md", "2024-01-01"),
 ("Fgytv.", "tv/1997/155", "1997. évi CLV. törvény", "17/B. §", "0017b.md", "2022-12-27"),
 ("Áfa tv.", "tv/2007/127", "2007. évi CXXVII. törvény", "169. §", "0169.md", "2020-07-01"),
 ("Áfa tv.", "tv/2007/127", "2007. évi CXXVII. törvény", "82. §", "0082.md", "2024-01-01"),
 ("Áfa tv.", "tv/2007/127", "2007. évi CXXVII. törvény", "58. §", "0058.md", "2019-01-01"),
]
LAW_EVENTS = {"tv/2007/127", "tv/1995/117", "tv/1996/81", "tv/2012/147", "tv/2022/13", "tv/2012/1", "tv/1997/81",
              "tv/2000/100", "tv/1990/100"}
def kivonat(szavak, n=60):
    s = " ".join(szavak)
    return s if len(szavak) <= n else " ".join(szavak[:n]) + " …"
ki = []
for i, (rov, act, cit, prov, fajl, nap) in enumerate(VAL, 1):
    path = f"{act}/{fajl}"
    log = g("log", "--first-parent", "--format=%H%x1f%B%x1e", "main", "--", path)
    recs = [r.strip().split("\x1f", 1) for r in log.split("\x1e") if r.strip()]
    tal = [(sha, tr(msg)) for sha, msg in recs]
    idx = next(j for j, (sha, t) in enumerate(tal) if t.get("In-force") == nap)
    sha, t = tal[idx]
    elozo = tal[idx + 1][1].get("In-force") if idx + 1 < len(tal) else None
    st = g("diff-tree", "-r", "--no-commit-id", "--name-status", sha + "^", sha, "--", path).split("\t")[0].strip()
    regi = g("show", f"{sha}^:{path}") if st != "A" else ""
    uj = g("show", f"{sha}:{path}") if st != "D" else ""
    a, b = regi.split(), uj.split()
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    torolt, beszurt, n = [], [], 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal": continue
        n += max(i2 - i1, j2 - j1)
        torolt += a[i1:i2] + (["|"] if i2 > i1 else [])
        beszurt += b[j1:j2] + (["|"] if j2 > j1 else [])
    ki.append({"id": f"E{i:02d}", "aktus": rov, "act_path": act, "citation": cit, "provision": prov,
               "provision_path": path, "in_force_date": nap, "elozo_allapot": elozo,
               "change_type": {"A": "added", "M": "changed", "D": "removed"}[st], "change_size": n, "amended_by": None,
               "source_url": t.get("Source"), "eli": t.get("Eli"), "korpusz_commit": sha,
               "fedes": "law_events" if act in LAW_EVENTS else "provision",
               "valtozas": {"torolt": kivonat([w for w in torolt if w != "|"] if len(torolt) < 3 else torolt),
                            "beszurt": kivonat([w for w in beszurt if w != "|"] if len(beszurt) < 3 else beszurt)}})
json.dump({"leiras": "20 VALÓDI múltbeli jogszabályváltozás a hungary-law korpuszból (Tamas54/hungary-law, main; "
                     "forrás: NJT). Az `amended_by` a korpuszban nincs kitöltve.",
           "korpusz_main": g("rev-parse", "main").strip(), "esetek": ki}, sys.stdout, ensure_ascii=False, indent=1)
