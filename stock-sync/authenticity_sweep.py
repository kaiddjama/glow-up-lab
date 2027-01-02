#!/usr/bin/env python3
"""Authenticity sweep driver (run from a Claude session in the cloud; needs the gh CLI and no secret).
1) splits the ASIN list into chunks and runs the "Amazon.ae browser probe" workflow in mode=dump (one runner per chunk, 1 reader each);
2) downloads the saved pages, finds the sellers of the offers, runs the workflow again in mode=sellers (seller profiles);
3) writes the verdict of every ASIN with authenticity_report.py (JSON).
Usage: python3 -I authenticity_sweep.py ASIN_FILE OUT_DIR [BRANCH] [CHUNK]
  ASIN_FILE: ASINs separated by spaces or lines. BRANCH: a branch that holds this code (default: the current branch).
Read-only on Amazon.ae and on the shop. Writes only OUT_DIR. Takes about 10 s per page and per runner."""
import io
import json
import os
import subprocess
import sys
import time
import zipfile

REPO = "kaiddjama/glow-up-lab"
WORKFLOW = "browser-probe.yml"


def gh(*a, inp=None):
    return subprocess.run(["gh", *a], capture_output=True, check=True, input=inp).stdout


def api(path, *a):
    return gh("api", path, *a).decode()


def dispatch(branch, mode, asins):
    gh("api", "-X", "POST", f"repos/{REPO}/actions/workflows/{WORKFLOW}/dispatches", "-f", f"ref={branch}",
       "-f", f"inputs[mode]={mode}", "-f", "inputs[asins]=" + " ".join(asins))
    time.sleep(6)


def latest_run_ids(branch, n):
    out = json.loads(api(f"repos/{REPO}/actions/workflows/{WORKFLOW}/runs?branch={branch}&event=workflow_dispatch&per_page=30"))
    return [r["id"] for r in out["workflow_runs"]][:n]


def wait(ids, limit=3 * 3600):
    t0 = time.time()
    while time.time() - t0 < limit:
        st = {i: json.loads(api(f"repos/{REPO}/actions/runs/{i}")) for i in ids}
        if all(r["status"] == "completed" for r in st.values()):
            return st
        time.sleep(30)
    raise SystemExit("timeout waiting for the runs")


def run_all(branch, mode, chunks, wave=int(os.environ.get("WAVE", "14"))):
    """At most `wave` runs at a time, so the stock and order workflows keep free runners."""
    ids = []
    for i in range(0, len(chunks), wave):
        part = chunks[i:i + wave]
        for c in part:
            dispatch(branch, mode, c)
        new = latest_run_ids(branch, len(part))
        wait(new)
        ids += new
        print(mode, "runs done:", len(ids), "/", len(chunks), flush=True)
    return ids


def download(run_id, dest):
    arts = json.loads(api(f"repos/{REPO}/actions/runs/{run_id}/artifacts"))["artifacts"]
    for a in arts:
        z = zipfile.ZipFile(io.BytesIO(gh("api", f"repos/{REPO}/actions/artifacts/{a['id']}/zip")))
        z.extractall(dest)


def main():
    asin_file, out = sys.argv[1], sys.argv[2]
    branch = sys.argv[3] if len(sys.argv) > 3 else subprocess.check_output(["git", "rev-parse", "--abbrev-ref", "HEAD"]).decode().strip()
    chunk = int(sys.argv[4]) if len(sys.argv) > 4 else 150
    asins = sorted(set(open(asin_file).read().split()))
    os.makedirs(out, exist_ok=True)
    chunks = [asins[i:i + chunk] for i in range(0, len(asins), chunk)]
    print(len(asins), "ASINs,", len(chunks), "runs", flush=True)
    ids = run_all(branch, "dump", chunks)
    pdirs = []
    for i in ids:
        d = f"{out}/pages-{i}"
        os.makedirs(d, exist_ok=True)
        download(i, d)
        pdirs.append(d)
    here = os.path.dirname(os.path.abspath(__file__))
    seller_ids = subprocess.check_output([sys.executable, "-I", f"{here}/authenticity_report.py", "ids", *pdirs]).decode().split()
    print(len(seller_ids), "sellers to read", flush=True)
    sdirs = []
    if seller_ids:
        sc = [seller_ids[i:i + 60] for i in range(0, len(seller_ids), 60)]
        sids = run_all(branch, "sellers", sc)
        for i in sids:
            d = f"{out}/sellers-{i}"
            os.makedirs(d, exist_ok=True)
            download(i, d)
            sdirs.append(d)
    res = subprocess.check_output([sys.executable, "-I", f"{here}/authenticity_report.py", "check", *pdirs, "--", *sdirs])
    open(f"{out}/verdicts.json", "wb").write(res)
    v = json.loads(res)
    from collections import Counter
    print(Counter(x["verdict"] for x in v.values()), "-> " + out + "/verdicts.json", flush=True)
    missing = [a for a in asins if a not in v]
    print(len(missing), "ASINs not read (page error):", " ".join(missing[:40]))


main()
