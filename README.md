# Description
A minimal domain-specific language (DSL) interpreter for NDN-less syntax.  
Currently supports several simple operations.
# Setup
## Start Environment (Docker)
Build and start NFD and Producer. If a local `seed/` directory is present,
the Makefile also enables the optional Seed server.
```bash
make all
```
The Producer runs `examples/producer.py`, which serves fixed sample data at
`/data/remote` and `/height/Mt.Fuji`. To run it directly from a checkout with
Python dependencies installed and NFD running, use `python3 examples/producer.py`.

## Serve a function over gRPC

Install the optional gRPC dependencies with `pip install '.[grpc]'`, then run:

```bash
ndnc serve path/to/function.ndn --port 50051
```

`ndnc serve` requires a function source and starts the gRPC function server.
The existing `ndnc serve --grpc ...` syntax is also accepted. To run the sample
NDN Producer previously started by bare `ndnc serve`, use
`python3 examples/producer.py` instead.

## Register a function on Kubernetes

Create a local function under `func/`, which is ignored by Git:

```bash
mkdir -p func
cat > func/hello.py <<'PY'
def main():
    return "hello world!"
PY

ndnc apply func/hello.py
```

Runs `kubectl` over SSH on host `ndnc`, creates a function-utils Registerer
Job in the `ndn` namespace using the remote kubectl context. It waits for the Job to
finish and prints only the `Function placement result:` log line to stdout.
`Applying function...` is printed to stderr after Job creation and every five seconds while waiting.
Container error logs, including multiline details, are printed to stdout on
placement failure. Failures return a nonzero exit status with a message on stderr.
The function name is the filename
without its extension (`hello`); `.py` and `.ndn` select the Python and NDN
runtimes. CPU, memory, and bandwidth preferences default to `medium`.
Override individual preferences with `--cpu`, `--memory`, or `--bandwidth`, using
`high`, `medium`, or `low`. Unspecified preferences remain `medium`.

```bash
ndnc apply func/hello.py --requirements func/requirements.txt --cpu high --memory low --bandwidth high
```

Python functions define `main()` or `main(input_bytes, args)` and return `str`,
`bytes`, or `None`. Use the two-argument form to receive binary input and arguments.
Existing `execute(input_bytes, args)` functions are also supported;
`main` takes precedence when both are defined. This requires the updated Python
function runtime image. Use `--requirements path/to/requirements.txt` when dependencies
are needed. Without it, no dependencies are added. A specified file must exist.

```bash
ndnc apply func/hello.py --requirements func/requirements.txt
```

Use `--files` to bundle files alongside the source. For example:

```bash
ndnc apply print_image.ndn --files sample.png
```

Multiple files can be passed after `--files`; each is placed alongside the source using its filename.

Requires SSH access, `kubectl` on the SSH host, access to create/read Jobs and read
Pod logs in the namespace, and the existing
Manager, Seed, and NDN DHCP services. Completed Jobs are cleaned up after one hour.

## Run a script through the cluster NFD

```bash
ndnc run func/call-hello.ndn
```

`run` executes the script locally through the existing NFD tunnel at
`tcp4://127.0.0.1:16363`. Script output appears directly in the local terminal.
It does not create an Invoker Job or open another SSH tunnel.

Arguments and result files are supported:

```bash
ndnc run path/to/script.ndn 10 20
ndnc run func/call-hello.ndn --result-file result.json
ndnc run func/call-hello.ndn --output result.txt
```

Output files are saved locally and contain the script's return value. Use `print`
to display a value in the terminal and `return` to save it with `--output` or
`--result-file`.

Keep this tunnel running in another terminal before making network calls:

```bash
ssh -T -o ExitOnForwardFailure=yes \\
    -L 127.0.0.1:16363:127.0.0.1:6363 ndnc \\
    'kubectl -n ndn port-forward --address 127.0.0.1 svc/nfd-peer-0 6363:6363'
```

`NDN_CLIENT_TRANSPORT` overrides the default connection. `NDN_ROUTER_PREFIX`
defaults to `/ndn-router-0`, matching `nfd-peer-0`, and can also be overridden.

## Check Logs
```bash
make logs
```
## Stop Environment
```bash
make down
```

# Seed Server

`seed/` is a local-only development server and is not tracked by Git.
It is not required by ndnc. New checkouts can build and run without it;
`make run` defaults to `examples/remote.ndn` in that case. When `seed/main.py`
is present, Make enables the `seed` Compose profile and retains the
`examples/remote_modify.ndn` default. With Compose directly, use
`docker compose --profile seed up -d --build` to include the local Seed server.
The registration scripts below require that server; other remote function
servers can be used independently.
The registration scripts and `seed/test_seed.py` are also local-only files
under `seed/` and are not included in new checkouts.

Runtime image dependencies are defined in the root `requirements.txt`,
independently of the local Seed files.

The seed server listens on the `/seed` prefix and accepts NDN function registration and deletion.

## Register functions

```bash
python3 seed/setup_seed_modify.py
# example output: created: /remote_modify

python3 seed/setup_seed_feet.py
# example output: created: /m_to_feet
```

After registration, `ndnc` sends an Interest in the form `/function/(<args>)`.
Ordinary arguments are evaluated before they are embedded in the Interest name.
Direct `interest` arguments are passed as NDN name references for the remote
endpoint to fetch. Remote request failures propagate as errors; ndnc does not
fetch function source code or execute a local fallback.

Interest responses and function results are cached in memory within the process.
No disk cache is read or written. Cached values are discarded when the process exits.

## content_type

| value | behavior |
|---|---|
| `ndn` | executes `.ndn` code on each Interest and returns the result |
| `static` | returns the `content` string as-is |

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
