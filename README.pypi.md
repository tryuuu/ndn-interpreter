# ndnc

A DSL interpreter for transparent distributed execution over NDN (Named Data Networking).

Write code without thinking about where it runs — local or remote. The system handles it.

## Installation

```bash
pip install ndnc
```

## Usage

### Register a function on Kubernetes

Create a local function under `func/`, which is ignored by Git in this repository:

```bash
mkdir -p func
cat > func/hello.py <<'PY'
def main():
    return "hello world!"
PY

ndnc apply func/hello.py
```

Uses kubectl on the SSH host `ndnc` to create a function-utils Registerer Job in
namespace `ndn`. It waits for the Job to finish and prints only the
`Function placement result:` log line to stdout. `Applying function...` is printed
to stderr after Job creation and every five seconds while waiting. On placement failure, container
error logs, including multiline details, are printed to stdout. Failures return a
nonzero exit status with a message on stderr. Requires permission to create/read
Jobs and read Pod logs.
The filename determines the function
name (`hello`); preferences default to `medium`. Override individual preferences
with `--cpu`, `--memory`, or `--bandwidth` (`high`, `medium`, or `low`); unspecified
preferences remain `medium`.

```bash
ndnc apply func/hello.py --requirements func/requirements.txt --cpu high --memory low --bandwidth high
```

Requires SSH access, remote `kubectl`, and an existing
NDN deployment with Manager, Seed, and DHCP services. Python functions define
`main()` or `main(input_bytes, args)` and return `str`, `bytes`, or `None`.
Use the two-argument form to receive binary input and arguments.
Existing `execute(input_bytes, args)` functions are also supported; `main` takes
precedence when both are defined. This requires the updated Python function runtime image.
Use `--requirements path/to/requirements.txt` when dependencies are needed.
Without it, no dependencies are added. A specified file must exist.
Use `--files` to bundle files alongside the function source, for example:

```bash
ndnc apply print_image.ndn --files sample.png
```

```bash
ndnc apply func/hello.py --requirements func/requirements.txt
```

`.ndn` sources are also supported. Completed Jobs are cleaned up after one hour.

### Run a `.ndn` script

```bash
ndnc run path/to/script.ndn
```

`run` executes locally through an existing NFD tunnel at `tcp4://127.0.0.1:16363`.
Output appears directly in the terminal. It does not create an Invoker Job or
open another SSH tunnel.

```bash
ndnc run func/call-hello.ndn
ndnc run path/to/script.ndn --output result.bin
ndnc run path/to/script.ndn --result-file result.json
```

`--output` and `--result-file` save the return value on the local machine.
Keep this tunnel running in another terminal:

```bash
ssh -T -o ExitOnForwardFailure=yes \\
    -L 127.0.0.1:16363:127.0.0.1:6363 ndnc \\
    'kubectl -n ndn port-forward --address 127.0.0.1 svc/nfd-peer-0 6363:6363'
```

`NDN_CLIENT_TRANSPORT` overrides the default connection. `NDN_ROUTER_PREFIX`
defaults to `/ndn-router-0`, matching `nfd-peer-0`, and can also be overridden.

### Run with arguments

```bash
ndnc run path/to/script.ndn arg0 arg1
```

### Start a gRPC function server

```bash
pip install 'ndnc[grpc]'
ndnc serve path/to/function.ndn --port 50051
```

`ndnc serve` requires a function source. The existing `--grpc` flag is accepted
for compatibility. The fixed-data NDN Producer is a repository example: from a
checkout with NFD running, start it with `python3 examples/producer.py`.

## Examples

Fetch data by NDN name and print it:

```ndn
let height = interest "/height/Mt.Fuji/"
print height
```

Fetch data and convert units with a registered remote function:

```ndn
let height_m = interest "/height/Mt.Fuji/"
let height_ft = m_to_feet(height_m)
print height_ft
```

> These examples require NFD and a Producer serving `/height/Mt.Fuji`, such as
> `examples/producer.py`. The unit conversion example also requires a remote
> function server providing `m_to_feet`.

## Requirements

- Python 3.10+
- [python-ndn](https://python-ndn.readthedocs.io/)

## NDN Network Requirements

`ndnc apply` creates a Registerer Job through SSH host `ndnc` and requires Manager,
Seed, DHCP, and NFD services in the cluster, plus permission to create/read Jobs
and read Pod logs. `ndnc run` uses the existing NFD tunnel; it requires no Invoker
Job or Invoker image.

Direct use of the Python interpreter API still requires its own NFD connection.

Function calls use remote function endpoints. Request failures propagate as
errors; ndnc does not fetch function source code or execute a local fallback.

Interest responses and function results are cached in memory within the process.
No disk cache is read or written. Cached values are discarded when the process exits.

## Function return values

Use `return` to produce a function result. It stops execution of the current
script/function. `print` writes to stdout only and is never used as the result.
Without a `return`, the result is `None`
(an empty response over the text NDN/gRPC interface).

Function (`average.ndn`):

```ndn
let avg = (arg0 + arg1) / 2
return avg
```

Caller:

```ndn
let result = average(10, 20)
print result
```

For CLI integrations, keep logs on stdout and write the return value separately:

```sh
ndnc run --result-file result.json average.ndn 10 20
```

`result.json` contains JSON `15`. `ndnc run` does not automatically print return
values. This also applies to `exec_in_context`.
Existing function scripts that used `print` as their return value must change to
`return`. Caller scripts that print results remain unchanged.

Release: the existing release-branch workflow increments the package version
from 0.0.6 to 0.0.7. Publish that version before building the function runtime and
invoker images pinned to 0.0.7; deploy both images before registering scripts using
`return`.

## Returning an image

```ndn
return interest "/print_image"
```

Returns the image served by `/print_image` and stops execution.
The Producer must already serve that image.

All function calls use remote endpoints; `concat` and `put_image` are not
built-in local functions.

Save a result with `ndnc run --output received.png script.ndn`.
