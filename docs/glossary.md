# Glossary

```{glossary}
series code
  The identifier the BdE gives a series, for example `D_1NBAF472` (one-year
  Euribor). Codes are case-sensitive and may contain `#` or `%`, which the
  client percent-encodes. The service has no search: codes come from the BIEST
  tool and the CSV and Excel files behind the BdE's statistical tables.

favoritas
  The service's latest-value request. See
  {py:meth}`~bde.BdEClient.get_latest` and {py:class}`~bde.LatestValue`.

listaSeries
  The service's series request: metadata plus observations over a range. See
  {py:meth}`~bde.BdEClient.get_observations`,
  {py:meth}`~bde.BdEClient.get_metadata` and {py:class}`~bde.SeriesInfo`.

rango
  The range a `listaSeries` request asks for: a year (`2024`) or a period code
  that depends on the frequency (daily `3M`, `12M`, `36M`; monthly and quarterly
  `30M`, `60M`, `MAX`; annual `60M`, `MAX`; half-yearly only a year). The client
  also takes `MAX` for daily and half-yearly series and fetches them year by
  year.

frequency
  `codFrecuencia`: `D` (daily), `M` (monthly), `Q` (quarterly), `S`
  (half-yearly) or `A` (annual). The client dates every observation but the
  daily ones by the first day of the period. The service does so too, except
  for half-years, which it dates 1 June and 1 December.

idioma
  The language parameter: `en` or `es`.
```
