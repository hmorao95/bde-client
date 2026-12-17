# Test fixtures

These JSON files are not Banco de España data. They have the shape of the
answers of the BdE web service (`favoritas` and `listaSeries`): the series
codes, labels, descriptions, units, observation dates, gaps and links are as
the service returned them on 2026-12-11. Every number and text that carries
data has been replaced:

- the observation values and the latest values follow simple made-up formulas
  (each series rises by a fixed step per period);
- the first, last, minimum and maximum values in the metadata are recomputed
  from those formulas;
- the Source and Notes texts read "Test source (made up)" / "Made-up note for
  the tests." (Spanish: "Fuente de prueba (inventada)" / "Nota inventada para
  las pruebas.").

The `error_*.json` files are the service's own error answers, unchanged.
