"""Build the labelled, integer-only proxy workload from the vendored UCI images."""
import csv
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
SOURCE = DATA / "digits.csv.gz"
HASH = "09f66e6debdee2cd2b5ae59e0d6abbb73fc2b0e0185d2e1957e9ebb51e23aa22"


def distances(x, bank):
    # Signed 32-bit accumulators suffice for 64 pixels with amplitudes <= 16.
    return (x * x).sum(1)[:, None] + (bank * bank).sum(1) - 2 * (x @ bank.T)


def pool(x):
    return (x.reshape(-1, 4, 2, 4, 2).sum((2, 4)) + 2).reshape(-1, 16) // 4


def shift(images, dy, dx):
    shifted = np.zeros_like(images)
    shifted[:, max(0, dy):8 + min(0, dy), max(0, dx):8 + min(0, dx)] = images[
        :, max(0, -dy):8 - max(0, dy), max(0, -dx):8 - max(0, dx)]
    return shifted


def prototypes(x, labels, k):
    banks = []
    for digit in range(10):
        members = x[labels == digit]
        centers = members[np.arange(k) * len(members) // k].copy()
        for _ in range(8):
            group = distances(members, centers).argmin(1)
            for j in range(k):
                cluster = members[group == j]
                if len(cluster):
                    centers[j] = (cluster.sum(0) + len(cluster) // 2) // len(cluster)
        banks.extend(centers)
    return np.array(banks, dtype=np.int32)


def prediction(x, bank, k, scale):
    d = distances(x, bank).reshape(len(x), 10, k).min(2)
    # Center at +127 then clip to int8. Margin is the native top-two logit gap.
    logits = 127 - np.minimum(255, (d - d.min(1)[:, None]) * 128 // scale)
    ranked = np.partition(logits, -2, axis=1)
    return logits.argmax(1), ranked[:, -1] - ranked[:, -2]


def margin_scale(x, bank, k):
    d = distances(x, bank).reshape(len(x), 10, k).min(2)
    first = np.partition(d, 1, axis=1)[:, :2]
    return max(1, int(np.median(first[:, 1] - first[:, 0])))


def classify_heavy(x, training, labels):
    # 1-nearest neighbour with five shift hypotheses; chunk to bound working RAM.
    variants = [shift(x.reshape(-1, 8, 8), dy, dx).reshape(-1, 64)
                for dy, dx in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))]
    result = []
    for offset in range(0, len(x), 48):
        d = np.minimum.reduce([distances(v[offset:offset + 48], training) for v in variants])
        result.extend(labels[d.argmin(1)])
    return np.asarray(result)


def quantize(x, bits):
    # Map the full input range to uint8 and center for signed native transmission.
    # Reconstruct the midpoint of each uniform bin and map back to sensor units.
    byte = (x * 255 + 8) // 16
    width = 1 << (8 - bits)
    return ((byte // width * width + width // 2) * 16 + 127) // 255


def main():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != HASH:
        raise ValueError("UCI digits archive checksum mismatch")
    with gzip.open(SOURCE, "rt") as f:
        data = np.loadtxt(f, delimiter=",", dtype=np.int32)
    train_mask = np.arange(len(data)) % 3 != 0
    train, labels = data[train_mask, :64], data[train_mask, 64]
    test, truth = data[~train_mask, :64], data[~train_mask, 64]
    local = prototypes(pool(train), labels, 1)
    small = prototypes(train, labels, 4)
    lscale = margin_scale(pool(train), local, 1)
    sscale = margin_scale(train, small, 4)
    model = {"local": local.tolist(), "small": small.tolist(), "local_scale": lscale,
             "small_scale": sscale}
    (DATA / "digit_heads.json").write_text(json.dumps(model, separators=(",", ":")) + "\n")
    rows = []
    stats = {}
    rng = np.random.Generator(np.random.PCG64(8118))
    for hard in (0, 1):
        x = test.copy()
        if hard:
            for i, im in enumerate(test.reshape(-1, 8, 8)):
                dy, dx = ((1, 0), (-1, 0), (0, 1), (0, -1))[i % 4]
                moved = shift(im[None], dy, dx).reshape(64)
                x[i] = np.clip((3 * moved + 2) // 4 + rng.integers(-2, 3, size=64), 0, 16)
        cls, margin = prediction(pool(x), local, 1, lscale)
        records = [dict(sample_id=int(i), hard=hard, local_q=int(q), local_correct=int(p == y))
                   for i, q, p, y in zip(np.flatnonzero(~train_mask), margin, cls, truth)]
        for bits in (2, 4, 8):
            decoded = quantize(x, bits).astype(np.int32)
            middle, mq = prediction(decoded, small, 4, sscale)
            large = classify_heavy(decoded, train, labels)
            for i, row in enumerate(records):
                row[f"t1_q{bits}"] = int(mq[i])
                row[f"t1_correct{bits}"] = int(middle[i] == truth[i])
                row[f"t2_correct{bits}"] = int(large[i] == truth[i])
        rows.extend(records)
        stats["corrupted" if hard else "clean"] = {
            key: sum(row[key] for row in records) for key in records[0] if "correct" in key}
    with (DATA / "digits_replay.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    report = {"train_images": len(train), "test_images": len(test), "source_sha256": HASH,
              "local_margin_scale": lscale, "small_margin_scale": sscale, "correct_counts": stats}
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results/digits.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Digits replay: {len(rows)} held-out image/condition cases")


if __name__ == "__main__":
    main()
