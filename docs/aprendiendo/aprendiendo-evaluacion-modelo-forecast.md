# Aprendiendo: evaluación del modelo de pronóstico

Guía didáctica de la evaluación de confiabilidad del pronóstico mensual de
ingresos de Nexova. Describe cómo se comprobó el ajuste del modelo, cuánto
cambia el error al usar más historia y qué límites tienen las conclusiones.
La implementación y los resultados detallados están en
`data/process/evaluate_temporal_cv.py`,
`data/process/plot_forecast_learning_curve.py` y
`data/eval/evaluation_report.md`.

## 1. Para qué sirve esta evaluación

Un pronóstico puede parecer preciso al medirlo sobre los mismos meses usados
para entrenar y fallar cuando se aplica a meses nuevos. Esta evaluación mide
ese salto respetando el calendario y ayuda a responder tres preguntas:

- ¿Hay una diferencia grande entre el error de entrenamiento y el de meses no
  vistos, compatible con sobreajuste?
- ¿El rendimiento cambia mucho cuando se amplía la historia disponible?
- ¿El pronóstico de muchos meses seguidos empeora respecto a predecir cada mes
  cuando el anterior ya se conoce?

Las respuestas orientan qué investigar; no garantizan resultados futuros ni
identifican por sí solas causas comerciales.

## 2. Datos y modelo evaluados

Se utilizó la serie mensual consolidada de `revenue_usd`. El modelo es el
Random Forest existente, con 300 árboles, profundidad máxima 5, al menos 2
filas por hoja y `random_state=42`. La evaluación no cambió sus parámetros ni
reemplazó el modelo congelado.

Las variables describen información disponible hasta cada mes: ingresos de
meses anteriores (lags), medias y desviación móvil, tendencia y calendario
(mes, trimestre y seno/coseno del mes). Los primeros 12 meses de cada historia
llenan las ventanas y no son objetivos de entrenamiento.

Los meses de 2024–2025 siguen reservados como prueba final. No se usaron para
elegir parámetros ni para construir los folds de esta evaluación.

## 3. Validación temporal: aprender del pasado

En una validación aleatoria algunos meses futuros podrían acabar en
entrenamiento y meses pasados en validación. Eso daría una impresión poco
realista. Se usa una ventana expansiva: cada grupo de entrenamiento contiene
meses anteriores al año validado, y el siguiente añade un año de historia.

| Fold | Historia de entrenamiento | Objetivos útiles tras calentamiento | Año validado |
|---:|---|---:|---:|
| 1 | 2016–2018 | 24 | 2019 |
| 2 | 2016–2019 | 36 | 2020 |
| 3 | 2016–2020 | 48 | 2021 |
| 4 | 2016–2021 | 60 | 2022 |
| 5 | 2016–2022 | 72 | 2023 |

Cada validación tiene 12 meses. El código comprueba el orden de los índices,
que entrenamiento termine antes de validación y que los años validados avancen
sin solaparse. También reconstruye las variables de cada fold usando solo su
historia de entrenamiento, evitando calcular lags y medias móviles sobre toda
la serie antes de separarla.

## 4. Dos formas de predecir el año siguiente

La **validación de un paso** predice un mes con los ingresos reales conocidos
hasta el mes anterior. Al avanzar al mes siguiente, el ingreso del mes recién
terminado ya se considera observado.

La **validación recursiva** predice 12 meses seguidos. La predicción del primer
mes se usa para preparar las variables del siguiente; no consulta los ingresos
reales del año validado. Se parece al uso de un pronóstico de horizonte largo.

La diferencia entre ambas mediciones estima cuánto aumenta el error al usar
predicciones anteriores como historial. No es una descomposición causal exacta.

## 5. Cómo leer MAE, RMSE y la curva

**MAE** es el promedio del tamaño absoluto de los errores. Está en USD y se
interpreta como un desvío mensual típico.

**RMSE** también está en USD, pero penaliza más los errores grandes. Para
Nexova es útil como métrica prioritaria de riesgo presupuestario: un error
excepcionalmente alto puede perjudicar más que varios pequeños. Conviene
informar ambos: MAE da una referencia cotidiana y RMSE hace visible el peso de
fallos grandes.

La curva `data/eval/forecast_learning_curve.png` muestra MAE y RMSE para cada
tamaño de entrenamiento. Una línea de entrenamiento muy por debajo de las de
validación señala una brecha de generalización. Si las líneas de validación se
acercan al añadir historia, el modelo parece beneficiarse de más datos; si
cambian bastante entre folds, el resultado depende del periodo. No hay una
forma universalmente correcta: importa la distancia relativa y la estabilidad.

## 6. Resultados y conclusión

| Medición | RMSE medio ± desviación estándar |
|---|---:|
| Entrenamiento, medido sobre los datos de ajuste | 18.169 ± 3.489 USD |
| Validación de un paso | 60.600 ± 13.198 USD |
| Validación recursiva de 12 meses | 62.472 ± 13.174 USD |

La recursión añade en promedio unos **1.872 USD** de RMSE frente a la
validación de un paso: alrededor del **4,2 %** de la brecha total entre
entrenamiento y validación recursiva. La diferencia restante, unos **42.432
USD** al comparar entrenamiento con validación de un paso, mezcla posible
sobreajuste, el optimismo de medir sobre los datos de ajuste y diferencias
entre años.

El informe clasifica el resultado como **señal de sobreajuste y generalización
insuficiente**, con una advertencia: los datos no permiten atribuir toda la
brecha al sobreajuste ni demostrar una causa raíz. El RMSE de validación cambia
unos 13.000 USD entre folds, por lo que el rendimiento depende del año.

Como siguiente experimento concreto, se propone comparar el bosque actual con
uno más regularizado (`max_depth=3`, `min_samples_leaf=4`) en los mismos folds.
Se conservaría el candidato solo si mejora los errores de validación sin hacer
más inestables los resultados. Es una propuesta, no un cambio aplicado. El
holdout 2024–2025 debe seguir reservado para la comprobación final de la
configuración elegida.

## 7. Herramientas y reproducción

La evaluación utiliza dependencias Python ya declaradas por el pipeline:
pandas y NumPy para manejar la serie y resumir errores; scikit-learn para
`TimeSeriesSplit` y `RandomForestRegressor`; y Matplotlib para dibujar la curva.
No se añadió una dependencia nueva ni se necesitó una skill externa; se
reutilizaron los módulos y la documentación del proyecto.

Desde la raíz del repositorio, con las dependencias de
`data/process/requirements.txt` instaladas, ejecutar:

```powershell
python -m data.process.evaluate_temporal_cv
python -m data.process.plot_forecast_learning_curve
```

El primer comando muestra resultados por fold y medias con desviaciones
estándar. El segundo vuelve a evaluar los folds y guarda la imagen en
`data/eval/forecast_learning_curve.png`.

La prueba del orden temporal está en `tests/pipelines/test_temporal_cv.py`. En
esta entrega se ejecutaron directamente las dos funciones de prueba y ambas
pasaron. No se pudo ejecutar la suite con `pytest` porque no está instalado en
el entorno. La imagen se regeneró e inspeccionó y `git diff --check` no informó
errores.

## 8. Problemas encontrados y límites

- El error de entrenamiento por sí solo no estima cómo irá el modelo con meses
  futuros; debe leerse junto con la validación temporal.
- Comparar la validación recursiva con la de un paso ayuda a estudiar el efecto
  de encadenar predicciones, pero no separa todos los factores del error.
- Solo hay cinco años de validación, uno por fold. La desviación estándar
  describe la variación observada; no es un intervalo de confianza.
- `pytest` no estaba instalado. Las funciones de prueba se invocaron
  directamente, pero queda pendiente ejecutar el archivo con el runner cuando
  esté disponible.
- Las métricas del holdout 2024–2025 provienen de la evaluación congelada
  anterior; no deben confundirse con los promedios de validación 2019–2023.

El informe cuantitativo está en `data/eval/evaluation_report.md`; esta guía
explica cómo interpretarlo. El estado de la fase y la limitación del runner se
registran también en `memory-bank/progress.md`.
