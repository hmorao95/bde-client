# Installation

Requires Python 3.12 or newer.

```bash
uv add bde-client
# or
pip install bde-client
```

To work on the package itself, clone it and let uv create the environment:

```bash
git clone https://github.com/hmorao95/bde-client.git
cd bde-client
uv sync
uv run bde latest D_1NBAF472
```

## Optional extras

`as_polars=True` needs [polars](https://pola.rs/), an optional extra:

```bash
uv add "bde-client[polars]"
# or
pip install "bde-client[polars]"
```

`pyarrow` (Parquet export) is a regular dependency; Excel export uses
`openpyxl`, which comes with `wrapkit`.

## No API key

The BdE web service is public: no key or other secret is needed, for live use
or for the test suite.

## Building these docs

```bash
uv run --group docs sphinx-build docs docs/_build/html
```

Then open `docs/_build/html/index.html`.
