"""Stiahne vzorku z RoundaboutHD_Reid_subset (HF yl4300/RoundaboutHD) bez stiahnutia celeho 8 GB zipu.

Pre kazdu identitu auta (split + ID) vezme max PER_ID najvacsich vyrezov, prednostne z roznych kamier.
Vystup: dataset/roundabout/<split>_<id>/<subor>.jpg
"""
import pathlib
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from remotezip import RemoteZip

URL = "https://huggingface.co/datasets/yl4300/RoundaboutHD/resolve/main/RoundaboutHD.zip"
PER_ID = 4
OUT = pathlib.Path(__file__).resolve().parents[1] / "dataset" / "roundabout"

def pick(files):
    files = sorted(files, key=lambda i: -i.file_size)
    chosen, cams = [], set()
    for i in files:  # najprv po jednom z kazdej kamery
        cam = i.filename.rsplit("/", 1)[1].split("_")[1]
        if cam not in cams:
            chosen.append(i); cams.add(cam)
    chosen += [i for i in files if i not in chosen]
    return chosen[:PER_ID]

def main():
    with RemoteZip(URL) as z:
        ids = defaultdict(list)
        for i in z.infolist():
            if "Reid_subset" in i.filename and i.filename.endswith(".jpg"):
                split, fn = i.filename.split("/")[2:4]
                if split == "query_images":  # query = tie iste auta ako test
                    split = "test_images"
                ids[(split.split("_")[0], fn.split("_")[0])].append(i)
        jobs = [(k, i) for k, v in ids.items() for i in pick(v)]
    print(len(ids), "identit,", len(jobs), "vyrezov")

    local = threading.local()

    def get(job):
        (split, vid), info = job
        dst = OUT / f"{split}_{vid}" / info.filename.rsplit("/", 1)[1]
        if dst.exists():
            return
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not hasattr(local, "z"):  # jedno spojenie na vlakno (otvorenie stahuje cely adresar zipu)
            local.z = RemoteZip(URL)
        dst.write_bytes(local.z.read(info.filename))

    with ThreadPoolExecutor(8) as ex:
        for n, _ in enumerate(ex.map(get, jobs), 1):
            if n % 200 == 0:
                print(n, flush=True)

if __name__ == "__main__":
    main()
