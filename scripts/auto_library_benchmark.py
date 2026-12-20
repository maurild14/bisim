"""External evaluator cases, frozen before any implementation or trial.

New benchmark, not a reconstruction of the original 78. The evaluator must never
put its seed, generated corpus or private observations in any role workspace.
"""

import hashlib
import json
import secrets
from pathlib import Path

PINS = {
    "url": "https://github.com/sindresorhus/is-url-superb/commit/9a3d124e5513af792aa46174bf7ab17fcc10b91e",
    "newline": "https://github.com/sindresorhus/strip-final-newline/commit/4e80ba16dc381d4b86f5fb686cf66805d83a9c12",
}


def benchmark(seed):
    strings = []
    variants = []
    for i in range(6):
        host = hashlib.sha256(f"{seed}.{i}".encode()).hexdigest()[:9] + ".example"
        url = "https://" + host
        strings.extend(
            [
                url,
                host,
                host + ":8000",
                url + "/a b",
                url + "/a%20b",
                " \n" + url + "\t",
                "//" + host,
                "ftp://" + host,
                "http:" + host,
                "http://user:pass@" + host,
                "file:///" + host,
                "mailto:synthetic@" + host,
                url + "?a=1&b=2",
                url + "#part",
                url + "/a\tb",
                url + ":66789",
                url + "/%zz",
            ]
        )
        variants.extend(
            [
                [value, {"lenient": flag}]
                for value in [host, url, url + "/a b"]
                for flag in [True, False]
            ]
        )
    assert len(strings) == len(set(strings)) == 102
    variants.extend([[1], [None], [False], [{}], [[]]])
    samples = [
        "",
        "\n",
        "\r",
        "\r\n",
        "\n\n",
        "x ",
        "x \n",
        "x\r\n\r\n",
        "\tx\t\n",
        "x\ny",
        "é\n",
        seed + "\r\n",
    ]
    return {
        "url": [[s] for s in strings] + variants,
        "newline": [[s] for s in samples]
        + [[{"$bytes": s.encode().hex()}] for s in samples]
        + [[{"$bytes": "ff000d0a"}]],
    }


def freeze(directory):
    path = Path(directory) / "manifest.json"
    data = json.dumps(benchmark(secrets.token_hex(16)), separators=(",", ":")).encode()
    with path.open("xb") as f:
        f.write(data)
    return hashlib.sha256(data).hexdigest()


if __name__ == "__main__":
    import sys

    print(freeze(sys.argv[1]))
