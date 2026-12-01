# Evidencia técnica y guion de demostración

## Versión para la sustentación

En **Simulador** y **Ventas al crédito**, selecciona directamente de 1 a 6 cuotas. Cada periodo dura 15 días. Por ejemplo, 5 cuotas tienen un plazo de 75 días y 6 cuotas de 90 días. En **Clientes** se puede fijar un máximo por cliente. **Previsualizar** muestra el cronograma y valida el crédito disponible. Al confirmar, se guardan la cantidad de cuotas, la tasa efectiva del periodo y los vencimientos pactados. Las ventas históricas conservan sus cronogramas.

Las tasas operativas se redondean como porcentajes a siete decimales con `ROUND_HALF_UP` antes de usarse. El factor de anualidad, la cuota, el interés y los saldos de trabajo también se redondean a siete decimales. La tabla muestra importes cobrables en céntimos y la última cuota cancela el saldo. En la captura semestral anterior, las cuotas del tramo al 8 % eran S/ 251 372,54. Al aplicar la nueva regla, las tres primeras de ese tramo son S/ 251 372,55 y la última, S/ 251 372,51.

Al iniciar, `seed-showcase` archiva la tienda sintética anterior y crea la versión quincenal en una sola transacción. El botón **Entrar a la tienda demo** abre la nueva muestra. Se conservan los registros de otras tiendas y los reportes históricos.

## Diseño de datos

| Entidad PostgreSQL | Datos de entrada o relación | Datos de salida o control |
|---|---|---|
| `shops`, `users` | Zona IANA, usuario, perfil y pertenencia | Estado activo, hash y alcance de acceso |
| `products`, `clients` | Imagen, unidad y precios `NUMERIC(18,2)`. Moneda, límite, plazo, corte local, pago y tasas originales por cliente | Catálogo habilitado y condiciones validadas |
| `sales`, `sale_lines` | Cliente, productos, fecha, modalidad y cantidades | Condiciones pactadas, precios históricos, capital original y pendiente, gracia, interés y vencimiento |
| `installments` | Venta financiada | Número, vencimiento, saldo inicial, compensatorio, amortización, pago y saldo final |
| `statements`, `statement_sales`, `statement_installments` | Cliente, ciclo, moneda, compras y cuotas | Estado al corte, base de pago único e intereses por obligación |
| `payments`, `payment_allocations` | Cliente, fecha, importe recibido, liquidación confirmada y clave de reintento | Comprobante y desglose de mora, compensatorio y capital por obligación |

```mermaid
erDiagram
    SHOP ||--o{ USER : autoriza
    SHOP ||--o{ PRODUCT : ofrece
    USER ||--o| CLIENT : identifica
    CLIENT ||--o{ SALE : compra
    SALE ||--|{ SALE_LINE : contiene
    PRODUCT ||--o{ SALE_LINE : referencia
    SALE ||--o{ INSTALLMENT : programa
    CLIENT ||--o{ STATEMENT : recibe
    STATEMENT ||--o{ STATEMENT_SALE : lista
    SALE ||--o| STATEMENT_SALE : aparece
    STATEMENT ||--o{ STATEMENT_INSTALLMENT : presenta
    INSTALLMENT ||--o| STATEMENT_INSTALLMENT : aparece
    CLIENT ||--o{ PAYMENT : cancela
    PAYMENT ||--|{ PAYMENT_ALLOCATION : imputa
    STATEMENT o|--o| PAYMENT_ALLOCATION : liquida_pago_unico
    INSTALLMENT o|--o| PAYMENT_ALLOCATION : liquida_cuota
```

## Cálculo y transacciones

1. Convertir el instante de compra a la zona de la tienda. Compararlo con el corte pactado del mes, ajustando su día si el mes es corto. Si el instante es posterior, avanzar al siguiente corte. Buscar el primer día de pago pactado posterior al día de ese corte. Comparar la venta con el crédito disponible bajo bloqueo del cliente al confirmar.
2. Para pago único, calcular el interés entre compra y vencimiento en días calendario. Para mensual, capitalizar ese mismo tramo como gracia inicial y calcular las cuotas a 30 días comerciales con el método francés. Las fechas de cuota usan el día pactado original. La última liquida el saldo restante.
3. Convertir tasas en `Decimal`. Para una efectiva `e` de `b` días, el factor es `(1+e)^(d/b)`. Para nominal anual `j` con capitalización cada `c` días, es `(1+j*c/360)^(d/c)`. Los cálculos usan al menos 55 dígitos de precisión de trabajo. Los importes se registran a céntimos con `ROUND_HALF_UP`. La gracia capitalizada integra el capital comprometido de una venta mensual.
4. Tras el instante inclusivo de corte, emitir una vez el estado para cada cliente, moneda y vencimiento con movimientos. Reutilizar ese estado si se repite el proceso. Para el cobro, sumar la mora redondeada de cada obligación vencida. La obligación de pago único es el agregado impago del estado, y la de la modalidad mensual es cada cuota. La base comprende capital e interés programado.
5. Bajo bloqueo del cliente, buscar primero la clave de reintento y, si es nueva, volver a liquidar. Exigir el monto completo y guardar los importes imputados en el orden mora, compensatorio y capital. Reducir el saldo únicamente por el capital aplicado y confirmar toda la operación en una transacción. Si falla una escritura, revertir la operación.

## Demostración SI642 de la versión anterior

Usa fecha de corte 20 a las 18:00, pago pactado el 26 y zona `America/Lima`. Para distinguir historiales, usa un cliente ficticio distinto por escenario.

| Recorrido | Acción y resultado esperado |
|---|---|
| Francés mensual del PDF | Compra el 15/09/2026. Ver 11 días de gracia capitalizada y las tres cuotas del 26/10, 26/11 y 26/12. |
| Francés mensual posterior al corte | Compra el 21/09/2026. Ver 35 días de gracia hasta el 26/10 y primera cuota el 26/11. |
| Pago único, antes, al corte y después | Registrar tres compras de PEN 100, el 15/09, el 20/09 a las 18:00 y el 21/09. Al consultar el 27/09, el estado anterior contiene las dos primeras compras ordenadas. Con TEA compensatoria 24 % y moratoria 30 %, muestra PEN 200 de capital, PEN 1.02 de compensatorio y PEN 0.15 de mora. |
| Cobranza | Intentar ingresar PEN 100 y comprobar el rechazo. Ingresar PEN 201.17, mostrar comprobante y verificar que se liberaron PEN 200. La tercera compra mantiene PEN 100 pendientes. |
| Acceso y persistencia | Entrar como cliente, verificar su propio estado y comprobante. Entrar al otro comercio y comprobar que no aparece esa operación. Reiniciar y consultar de nuevo. |

## Material para la exposición

| Bloque | Pantalla o evidencia | Duración sugerida |
|---|---|---|
| Problema de Bodegas Gloria y solución multiestablecimiento | Inicio, Tiendas y perfiles | 2 min |
| Datos y cálculo | Clientes, cronograma del PDF y venta mensual posterior al corte | 4 min |
| Corte y pago único | Cuentas por cobrar, compras ordenadas, pago parcial rechazado, comprobante y crédito liberado | 5 min |
| Arquitectura y verificación | Modelo ER, migraciones, ejecución de pruebas y recuperación tras reinicio | 3 min |
| Cierre | Reportes y bitácora de uso de IA completada por el equipo | 1 min |

Las convenciones corresponden al enunciado SI642, pp. 2–3 y Anexo A. Las pruebas semanales conservan las 16 filas de las tres simulaciones del informe del Grupo 3 como evidencia del avance anterior.

## Simulador para la exposición

En **Simulador**, pulsa **Cargar ejemplo de bodega**. Se financian los S/ 400 del precio. La primera quincena tiene gracia total, con cuota cero e interés capitalizado. En el cuarto periodo la TEA baja de 24 % a 20 % y la cuota se recalcula con el saldo y los periodos restantes. Puedes cambiar los tres días de demora de esa cuota y observar el resultado. **Atraso de 5 días** abre un caso con TEA moratoria de 60 % y tasa efectiva del atraso de 0,6549181 %. La última cuota siempre queda sin gracia.

La conversión de tasas y el tratamiento de la gracia se contrastaron con *Matemática Financiera* de José M. Martín Senmache Sarmiento, 4.ª edición, pp. 72–73 y 257–259. Para la mora se siguió el apartado 6.3.10 del informe del Grupo 3. La prueba del ejemplo de clase usa 180 días para comparar con la captura. La pantalla de bodega usa 15 días fijos.
