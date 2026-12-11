# bde-client

A typed Python wrapper around the Banco de España (BdE)
[statistics web service](https://www.bde.es/webbe/en/estadisticas/recursos/api-estadisticas-bde.html).

It fetches the latest value of a series, its metadata and its full history,
and returns tidy [pandas](https://pandas.pydata.org/) DataFrames (`date`,
`series_code`, `description`, `value`, `unit`), with date bounds, a wide pivot,
CSV/Excel/Parquet export, incremental updates, an on-disk cache and a
[python-fire](https://github.com/google/python-fire) command line. Descriptions
come in English or Spanish. No API key is required.

```python
from bde import BdEClient

with BdEClient(lang="en") as client:
    client.get_latest("D_1NBAF472")  # latest one-year Euribor
    client.get_observations("D_1NBAF472", start="2020")
```

The import name is `bde`; the distribution is `bde-client`.

```{toctree}
:maxdepth: 2
:caption: Guide

installation
usage
```

```{toctree}
:maxdepth: 2
:caption: Reference

api
glossary
changelog
```
