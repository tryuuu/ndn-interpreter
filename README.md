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

## Run examples
Run the consumer in a container.
```bash
make run
```

Fetch local data:
```bash
make run S=examples/local.ndn
# example output: data from local
```

Fetch remote data via NFD:
```bash
make run S=examples/remote.ndn
# example output: data from remote
```

With a local Seed server, call a registered remote function (`remote_modify`):
```bash
make run S=examples/remote_modify.ndn
# example output: data from local modified
```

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
Arguments are evaluated before they are embedded in the Interest name. For
example, the value fetched by `interest "/capital/japan"` is passed to a
function as its `arg0`, rather than the NDN name `/capital/japan`.
`ndnc` calls this execution endpoint first. Only if the remote call fails does it
use a cached (or newly fetched) `/function-name/code` source as a local fallback.

## content_type

| value | behavior |
|---|---|
| `ndn` | executes `.ndn` code on each Interest and returns the result |
| `static` | returns the `content` string as-is |

## Function return values

Use `return` to produce a function result. It stops execution of the current
script/function. `print` writes to stdout only and is never used as the result.
Without a `return` or a standalone `put_image(...)`, the result is `None`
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
values. This also applies to cached function execution and `exec_in_context`.
Existing function scripts that used `print` as their return value must change to
`return`. Caller scripts that print results remain unchanged.

Release: the existing release-branch workflow increments the package version
from 0.0.6 to 0.0.7. Publish that version before building the function runtime and
invoker images pinned to 0.0.7; deploy both images before registering scripts using
`return`. Source-cache entries from before the migration may remain until their
TTL expires (300 seconds).

## Returning an image

```ndn
put_image("sample.png")
```

Returns the image and stops execution. Relative paths use the script directory.
The image must already exist on the producer.

Save a result with `ndnc run --output received.png script.ndn`.
Consumer scripts should use `return interest "/print_image"` to return the image.
