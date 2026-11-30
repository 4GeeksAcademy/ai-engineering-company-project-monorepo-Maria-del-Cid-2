# Evaluación de confiabilidad del pronóstico de ventas

## Resumen

La comparación adicional permite estimar qué parte de la brecha se relaciona con el pronóstico recursivo. En los mismos cinco folds, el RMSE de validación pasa de **60.600 USD** en modo de un paso a **62.472 USD** en modo recursivo de 12 meses. El aumento medio es **1.872 USD**, cerca del **4,2%** de la brecha original entre entrenamiento y validación recursiva (**44.304 USD**).

Por tanto, el uso recursivo explica una parte pequeña de la brecha medida. Al comparar de un paso con un paso, quedan **42.432 USD** entre el RMSE de entrenamiento y validación. Es compatible con sobreajuste, pero **no se puede atribuir todo ese resto al sobreajuste**: la métrica de entrenamiento es dentro de muestra y los folds de validación corresponden a años posteriores, por lo que también influyen cambios temporales. La conclusión adecuada es que hay una brecha de generalización clara y una señal de sobreajuste, pero estos resultados no aíslan su causa exacta.

## Qué se evaluó

Se mantuvo el Random Forest existente (300 árboles, profundidad máxima 5, mínimo 2 filas por hoja y `random_state=42`) y las features temporales ya desarrolladas. Se aplicó validación de ventana expansiva dentro de 2016–2023: cada fold añade un año de historia y valida el año siguiente, sin mezclar ni barajar meses.

| Fold | Historia para entrenar | Filas objetivo útiles | Validación |
|---:|---|---:|---|
| 1 | 2016–2018 (36 meses) | 24 | 2019 |
| 2 | 2016–2019 (48 meses) | 36 | 2020 |
| 3 | 2016–2020 (60 meses) | 48 | 2021 |
| 4 | 2016–2021 (72 meses) | 60 | 2022 |
| 5 | 2016–2022 (84 meses) | 72 | 2023 |

Para la validación **de un paso**, cada mes se pronostica usando los ingresos reales disponibles hasta el mes anterior. Para la validación **recursiva**, se pronostican los 12 meses seguidos y se usan las predicciones previas como lags. Ninguna de las dos usa los ingresos del período validado para entrenar el modelo. Los lags y estadísticas rodantes de entrenamiento se reconstruyen solo desde la historia de entrenamiento de cada fold.

## Resultados por fold

Todos los errores están en USD. MAE resume el error absoluto típico; RMSE da más peso a los errores grandes. “Entrenamiento” es error dentro de muestra; ambas columnas de validación se calculan en meses que no participaron en el ajuste.

| Fold | MAE entren. | MAE val. 1 paso | MAE val. recursiva | RMSE entren. | RMSE val. 1 paso | RMSE val. recursiva |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 16.845 | 61.954 | 64.861 | 24.156 | 68.294 | 71.025 |
| 2 | 13.017 | 43.359 | 46.696 | 17.441 | 48.570 | 51.856 |
| 3 | 12.674 | 62.356 | 65.652 | 15.000 | 68.616 | 71.465 |
| 4 | 14.310 | 39.180 | 39.609 | 17.339 | 44.239 | 44.803 |
| 5 | 14.175 | 69.140 | 68.772 | 16.908 | 73.284 | 73.211 |
| **Media ± desviación estándar** | **14.204 ± 1.638** | **55.198 ± 13.115** | **57.118 ± 13.074** | **18.169 ± 3.489** | **60.600 ± 13.198** | **62.472 ± 13.174** |

La recursión aumenta el RMSE en promedio **1.872 USD** y el MAE en **1.920 USD**. El efecto no es idéntico en todos los folds: en 2023, el error recursivo fue ligeramente menor que el de un paso. La brecha de RMSE de entrenamiento a validación de un paso es **42.432 USD**; la brecha total hasta la validación recursiva es **44.304 USD**. La diferencia entre años sigue siendo considerable: la desviación estándar del RMSE de validación ronda los **13.000 USD**.

## Curva de aprendizaje

La curva compara tres medidas para MAE y RMSE a medida que aumenta el tamaño del entrenamiento: error dentro de muestra, validación de un paso y validación recursiva de 12 meses.

![Curva de aprendizaje temporal del pronóstico](forecast_learning_curve.png)

La línea de validación de un paso queda cerca de la línea recursiva. Esto muestra que, en este experimento, alimentar lags con predicciones anteriores añade poco error medio frente al error ya presente al predecir meses no vistos. Las dos líneas de validación permanecen muy por encima del error de entrenamiento y cambian bastante según el año.

## Interpretación del ajuste

**Clasificación: señal de sobreajuste y generalización insuficiente; no hay evidencia para afirmar que la recursión sea la causa principal de la brecha.** Aproximadamente el **4,2%** de la brecha de RMSE medida corresponde al aumento medio entre la validación de un paso y la recursiva. El **95,8% restante** es la diferencia entre entrenamiento dentro de muestra y validación de un paso; incluye posible sobreajuste, optimismo propio de medir sobre los datos de ajuste y diferencias temporales entre los años.

Como referencia independiente, la evaluación congelada de 2024–2025 obtuvo RMSE de **61.749 USD** y un ingreso medio real de **959.363 USD**. El RMSE equivale al **6,44%** del ingreso medio mensual. El MSE congelado fue **3.812.985.067 USD²**. El MSE conserva unidades cuadradas; para expresarlo como porcentaje interpretable del ingreso se usa RMSE dividido por el ingreso medio, no MSE dividido directamente por ese promedio.

Para el costo de negocio conviene presentar MAE y RMSE: MAE comunica el desvío mensual absoluto típico; RMSE es la métrica prioritaria para vigilar errores grandes que podrían afectar presupuestos o compromisos ejecutivos. Esto concuerda con el énfasis del Anexo 1 en penalizar misses grandes mediante MSE.

## Acción correctiva propuesta

Probar una versión **más regularizada** del mismo Random Forest, cambiando `max_depth` de 5 a **3** y `min_samples_leaf` de 2 a **4**, y compararla contra el modelo actual con estos cinco folds. La hipótesis es que, con solo 24–72 objetivos útiles por fold y 15 features relacionadas entre sí, los árboles actuales pueden ajustar demasiado las particularidades de la historia. Mantener el candidato solo si reduce el RMSE medio de validación de un paso y recursivo, no aumenta la variación entre folds y reduce la brecha de entrenamiento. No sustituir el modelo congelado ni usar el holdout 2024–2025 para decidir esos parámetros; reservarlo para una comprobación final después de seleccionar la configuración.

Esta es una hipótesis concreta para probar, no una causa raíz demostrada. Si la regularización no reduce la brecha, el siguiente análisis debe estudiar cambios temporales y la definición del objetivo antes de modificar más parámetros.

## Límites

- Son cinco folds anuales de 12 meses; la desviación estándar mide variación observada entre años, no es un intervalo de confianza.
- El error de entrenamiento es dentro de muestra y, por tanto, optimista frente a meses no vistos.
- La diferencia de un paso a recursivo estima el efecto de usar lags predichos; no constituye una descomposición causal exacta de los errores.
- Las métricas congeladas de MSE, Gini y PSI pertenecen al holdout anterior. El Gini de 0,143 se basa en solo 3 anomalías de 24 meses; el PSI alto de features de ingresos indica cambio de distribución bajo su método, pero no demuestra su causa.

## Reproducción

Desde la raíz del repositorio, con las dependencias de `data/process/requirements.txt` instaladas:

```powershell
python -m data.process.evaluate_temporal_cv
python -m data.process.plot_forecast_learning_curve
```

El primer comando imprime resultados por fold, resúmenes y la comparación entre validación de un paso y recursiva. El segundo vuelve a evaluar los folds y guarda `data/eval/forecast_learning_curve.png`.
