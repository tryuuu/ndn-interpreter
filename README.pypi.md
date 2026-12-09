# ndnc

A DSL interpreter for distributed execution over [Named Data Networking](https://named-data.net/).

## Installation

Requires Python 3.10 or later.

```bash
pip install ndnc
```

## Run a script

```ndn
let height = interest "/height/Mt.Fuji/"
print height
```

```bash
ndnc run script.ndn
ndnc run script.ndn arg0 arg1
```

`print` writes to stdout; `return` produces a function result. Network requests require an NFD connection and a producer or remote function endpoint serving the requested name.

Configure ndnc to connect to the NFD in your cluster.

## Register a function

```python
# hello.py
def main():
    return "hello world!"
```

```bash
ndnc apply hello.py
ndnc apply hello.py --cpu high --memory low --requirements requirements.txt
ndnc apply print_image.ndn --files sample.png
```

`apply` registers a `.py` or `.ndn` function using its filename as the function name. Python functions can define `main()` or `main(input_bytes, args)` and return `str`, `bytes`, or `None`. Use `--cpu` and `--memory` to set resource preferences (`high`, `medium`, or `low`; default: `medium`). Use `--requirements` to supply Python dependencies and `--files` to bundle files with the function.

Registration requires SSH access to host `ndnc`, `kubectl`, permission to create/read Jobs and read Pod logs, and an existing NDN deployment with Manager, Seed, and DHCP services. The Python function runtime must support `main`.

## Serve over gRPC

```bash
pip install 'ndnc[grpc]'
ndnc serve path/to/function.ndn --port 50051
```

See the [repository](https://github.com/tryuuu/ndn-compiler) for setup and examples.
