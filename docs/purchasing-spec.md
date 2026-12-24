# Especificación del Módulo de Compras (Purchasing)

## Descripción General

El módulo de compras gestiona el ciclo de vida completo de las órdenes de compra a proveedores: desde la creación del borrador, el envío al proveedor, la recepción parcial o total de mercancía, hasta la cancelación. Al recibir mercancía, el sistema genera automáticamente movimientos de inventario (IN), actualiza stock, crea lotes y registra números de serie cuando aplique.

Desde S5.7:

- Cada línea lleva el IVA del código tributario de su producto y la orden lo suma por tarifa, como una venta (ver [IVA de compras](#iva-de-compras-s57)).
- Cada recepción guarda lo recibido con su IVA y abre la cuenta por pagar al proveedor ([payables-spec.md](payables-spec.md)).
- Lo recibido puede volver al proveedor con una devolución ([Devoluciones a proveedor](#devoluciones-a-proveedor-s57)).

---

## IVA de compras (S5.7)

- **El código sale del producto.** Al agregar una línea, toma el `taxCode` que tiene su producto ese día (`VAT_15`, `VAT_5`, `VAT_0`, `EXEMPT`…) y lo conserva aunque el producto cambie después. La tasa es `TaxCode.rate`, la misma fuente que ventas.
- **Cada línea guarda su IVA a precisión completa.** `taxAmount = quantityOrdered × unitCost × tasa / 100`.
- **La orden suma por tarifa**, como la factura del proveedor y como una venta sin descuento global (`tax_breakdown`):
  - agrupa las bases y los IVA de las líneas por código;
  - redondea cada grupo a centavos (half-up);
  - `tax` es la suma de esos grupos, `subtotal` la suma de las bases a centavos y `total = subtotal + tax`.
- **El costo nunca incluye el IVA.** El IVA no entra al costo promedio del stock (S5.6).
- **Recepciones y devoluciones** calculan sus totales igual, con la cantidad recibida o devuelta al costo y la tarifa de su línea.

Ejemplo (criterio de aceptación):

| Línea | Base | IVA |
|---|---|---|
| 10 × 2,50 al 15 % | 25,00 | 3,75 |
| 4 × 3,25 al 0 % | 13,00 | 0,00 |

`subtotal` 38,00, `tax` 3,75, `total` 41,75. `GET /purchase-orders/{id}` lo desglosa en `taxes`:

```json
[
  {"taxCode": "VAT_15", "rate": 15, "base": 25.00, "tax": 3.75},
  {"taxCode": "VAT_0", "rate": 0, "base": 13.00, "tax": 0.00}
]
```

La migración `9d3f6a2c8e14` dio a las líneas existentes el código actual de su producto y recalculó el IVA de todas las órdenes y los totales de todas las recepciones.

---

## Enums

### PurchaseOrderStatus

| Valor       | Descripción                                      |
| ----------- | ------------------------------------------------ |
| `draft`     | Borrador, permite edición de ítems y datos        |
| `sent`      | Enviada al proveedor, no se puede editar          |
| `partial`   | Recepción parcial de mercancía                    |
| `received`  | Toda la mercancía ha sido recibida                |
| `cancelled` | Orden cancelada                                   |

---

## Máquina de Estados

```
              send()           receive (parcial)
  DRAFT ──────────► SENT ─────────────────────► PARTIAL
    │                 │                            │
    │                 │     receive (completo)      │  receive (completo)
    │                 └──────────────────► RECEIVED ◄┘
    │                 │
    │    cancel()     │   cancel()
    └──► CANCELLED ◄──┘
              ▲
              │  cancel()
         PARTIAL ─┘
```

**Reglas de transición:**

| Desde      | Hacia       | Acción                                        |
| ---------- | ----------- | --------------------------------------------- |
| `draft`    | `sent`      | `POST /{id}/send`                             |
| `draft`    | `cancelled` | `POST /{id}/cancel`                           |
| `sent`     | `partial`   | `POST /{id}/receive` (recepción incompleta)   |
| `sent`     | `received`  | `POST /{id}/receive` (recepción completa)     |
| `sent`     | `cancelled` | `POST /{id}/cancel`                           |
| `partial`  | `received`  | `POST /{id}/receive` (se completa el faltante)|
| `partial`  | `cancelled` | `POST /{id}/cancel`                           |
| `received` | —           | Estado final, no permite más transiciones      |
| `cancelled`| —           | Estado final, no permite más transiciones      |

---

## Entidades

### PurchaseOrder

| Campo          | Tipo              | Requerido | Default     | Descripción                              |
| -------------- | ----------------- | --------- | ----------- | ---------------------------------------- |
| `id`           | `int`             | auto      | —           | ID único                                 |
| `supplierId`   | `int`             | sí        | —           | ID del proveedor                         |
| `orderNumber`  | `string`          | auto      | —           | Código único generado (`PO-{año}-{seq}`) |
| `status`       | `PurchaseOrderStatus` | auto  | `draft`     | Estado actual de la orden                |
| `subtotal`     | `number`          | auto      | `0`         | Suma de costos de todos los ítems, redondeada a centavos |
| `tax`          | `number`          | auto      | `0`         | IVA: cada tarifa redondeada a centavos y sumada (S5.7) |
| `total`        | `number`          | auto      | `0`         | subtotal + tax                           |
| `taxes`        | `TaxRate[] \| null` | auto  | —           | Base e IVA por tarifa, de la mayor a la menor; solo en `GET /{id}` |
| `notes`        | `string \| null`  | no        | `null`      | Notas opcionales                         |
| `expectedDate` | `datetime \| null`| no        | `null`      | Fecha esperada de entrega                |
| `createdAt`    | `datetime \| null`| auto      | —           | Fecha de creación                        |
| `updatedAt`    | `datetime \| null`| auto      | —           | Fecha de última actualización            |

> **Nota:** `orderNumber` se genera automáticamente con formato `PO-{año}-{secuencial:04d}`. Ejemplo: `PO-2026-0001`. Desde S3.3 el secuencial sale del contador de la empresa en `document_sequences` (ADR-0012), que se bloquea hasta que la orden se guarda: dos órdenes creadas a la vez reciben números distintos en lugar de un 409. El contador es continuo (no vuelve a 1 cada año; el año dice cuándo se creó la orden) y un borrador eliminado no devuelve su número.

### PurchaseOrderItem

| Campo             | Tipo     | Requerido | Default | Descripción                          |
| ----------------- | -------- | --------- | ------- | ------------------------------------ |
| `id`              | `int`    | auto      | —       | ID único                             |
| `purchaseOrderId` | `int`    | sí        | —       | ID de la orden de compra             |
| `productId`       | `int`    | sí        | —       | ID del producto                      |
| `productName`, `productSku` | `string?` | auto | — | Nombre y SKU del producto (solo en `GET /purchase-orders/{id}/items`) |
| `presentationId`  | `int?`   | no        | base    | Presentación en que se compra (S5.2): caja de 100, rollo de 50 m. Sin ella, la unidad base |
| `presentationName`| `string?`| auto      | —       | Nombre de la presentación (solo en `GET /purchase-orders/{id}/items`) |
| `unitFactor`      | `decimal`| auto      | `1`     | Unidades base de una de su presentación, copiado al agregar el ítem |
| `quantityOrdered` | `decimal` | sí        | —       | Cantidad pedida, en su presentación  |
| `quantityReceived`| `decimal` | auto      | `0`     | Cantidad recibida acumulada, en su presentación |
| `quantityReturned`| `decimal` | auto      | `0`     | Cantidad devuelta al proveedor, en su presentación (S5.7) |
| `unitCost`        | `number` | sí        | —       | Costo de una unidad de su presentación (una caja), sin IVA |
| `taxCode`         | `TaxCode`| auto      | el del producto | Código de IVA del producto al agregar la línea (S5.7) |
| `subtotal`        | `number` | auto      | —       | `unitCost × quantityOrdered`, sin IVA, a precisión completa |
| `taxAmount`       | `number` | auto      | —       | IVA de la línea a precisión completa; la orden redondea cada tarifa |

**Presentaciones (S5.2):** lo pedido, lo recibido, lo pendiente y el costo se cuentan en la
presentación del ítem (2 cajas a 3,00); al recibir, el stock, los movimientos y los lotes suben
cantidad × `unitFactor` en unidades base (2 cajas de 100 = 200 unidades). La cantidad admite los
decimales de la unidad del producto menos los del factor. La web sugiere como costo el de la
presentación (el propio o factor × el del producto).

**Campos calculados (no vienen del API, calcular en frontend):**

| Campo                | Fórmula                               |
| -------------------- | ------------------------------------- |
| `quantityPending`    | `quantityOrdered - quantityReceived`  |
| `quantityReturnable` | `quantityReceived - quantityReturned` |

### PurchaseReceipt

| Campo             | Tipo              | Requerido | Default | Descripción                    |
| ----------------- | ----------------- | --------- | ------- | ------------------------------ |
| `id`              | `int`             | auto      | —       | ID único                       |
| `purchaseOrderId` | `int`             | sí        | —       | ID de la orden de compra       |
| `notes`           | `string \| null`  | no        | `null`  | Notas de la recepción          |
| `receivedAt`      | `datetime \| null`| no        | `null`  | Fecha/hora de recepción        |
| `supplierInvoiceNumber` | `string \| null` | no  | `null`  | Factura del proveedor de esta entrega (`001-001-000000123`), hasta 20 caracteres (S5.7) |
| `subtotal`        | `number`          | auto      | —       | Lo recibido al costo de cada línea, sin IVA (S5.7) |
| `tax`             | `number`          | auto      | —       | Su IVA, por tarifa              |
| `total`           | `number`          | auto      | —       | Lo que se le debe al proveedor por ella: su cuenta por pagar |
| `createdAt`       | `datetime \| null`| auto      | —       | Fecha de creación del registro |

### PurchaseReceiptItem

| Campo                 | Tipo              | Requerido | Default | Descripción                              |
| --------------------- | ----------------- | --------- | ------- | ---------------------------------------- |
| `id`                  | `int`             | auto      | —       | ID único                                 |
| `purchaseReceiptId`   | `int`             | auto      | —       | ID del recibo                            |
| `purchaseOrderItemId` | `int`             | sí        | —       | ID del ítem de la orden                  |
| `productId`           | `int`             | sí        | —       | ID del producto                          |
| `quantityReceived`    | `decimal`         | sí        | —       | Cantidad recibida en esta entrega, en la presentación del ítem |
| `unitFactor`          | `decimal`         | auto      | `1`     | Factor del ítem de la orden (S5.2)       |
| `baseQuantity`        | `decimal`         | auto      | —       | quantityReceived × unitFactor: lo que entra al stock |
| `locationId`          | `int \| null`     | no        | `null`  | Ubicación de destino en almacén          |
| `lotNumber`           | `string \| null`  | no        | `null`  | Número de lote para trazabilidad         |
| `serialNumbers`       | `string[] \| null`| no        | `null`  | Números de serie individuales            |

---

## API Endpoints

**Base URL:** `/api/admin/purchase-orders`

### Órdenes de Compra

| Método   | Ruta              | Descripción                        |
| -------- | ----------------- | ---------------------------------- |
| `POST`   | `/`               | Crear orden de compra              |
| `GET`    | `/`               | Listar órdenes de compra           |
| `GET`    | `/{id}`           | Obtener orden por ID               |
| `PUT`    | `/{id}`           | Actualizar orden (solo en DRAFT)   |
| `DELETE` | `/{id}`           | Eliminar orden (solo en DRAFT)     |
| `POST`   | `/{id}/send`      | Enviar orden al proveedor          |
| `POST`   | `/{id}/cancel`    | Cancelar orden                     |
| `POST`   | `/{id}/receive`   | Registrar recepción de mercancía   |
| `GET`    | `/{id}/items`     | Listar ítems de la orden           |
| `GET`    | `/{id}/receipts`  | Listar recepciones de la orden     |

### Ítems de Orden de Compra

**Base URL:** `/api/admin/purchase-order-items`

| Método   | Ruta    | Descripción                               |
| -------- | ------- | ----------------------------------------- |
| `POST`   | `/`     | Agregar ítem a orden (solo en DRAFT)      |
| `PUT`    | `/{id}` | Actualizar ítem (solo si orden en DRAFT)  |
| `DELETE` | `/{id}` | Eliminar ítem (solo si orden en DRAFT)    |

---

## Detalle de Endpoints

### POST /api/admin/purchase-orders

Crea una nueva orden de compra en estado `draft`.

**Request Body:**

```json
{
  "supplierId": 5,
  "notes": "Compra de suministros Q1",
  "expectedDate": "2026-03-15T00:00:00Z"
}
```

| Campo          | Tipo              | Requerido | Validación       |
| -------------- | ----------------- | --------- | ---------------- |
| `supplierId`   | `int`             | sí        | `>= 1`           |
| `notes`        | `string \| null`  | no        | max 1024 chars   |
| `expectedDate` | `datetime \| null`| no        | formato ISO 8601 |

**Response (201):**

```json
{
  "id": 1,
  "supplierId": 5,
  "orderNumber": "PO-2026-0001",
  "status": "draft",
  "subtotal": 0,
  "tax": 0,
  "total": 0,
  "notes": "Compra de suministros Q1",
  "expectedDate": "2026-03-15T00:00:00Z",
  "createdAt": "2026-03-08T10:00:00Z",
  "updatedAt": "2026-03-08T10:00:00Z"
}
```

**Errores:**

| Código | Condición                       |
| ------ | ------------------------------- |
| 404    | Proveedor no encontrado         |
| 422    | Datos de validación inválidos   |

---

### GET /api/admin/purchase-orders

Lista órdenes de compra con filtros y paginación.

**Query Parameters:**

| Parámetro    | Tipo           | Default | Descripción                          |
| ------------ | -------------- | ------- | ------------------------------------ |
| `status`     | `string \| null` | —     | Filtrar por estado                   |
| `supplierId` | `int \| null`  | —       | Filtrar por proveedor (`>= 1`)       |
| `limit`      | `int`          | `10`    | Cantidad de resultados por página    |
| `offset`     | `int`          | `0`     | Desplazamiento para paginación       |

**Response (200):**

```json
{
  "items": [
    {
      "id": 1,
      "supplierId": 5,
      "orderNumber": "PO-2026-0001",
      "status": "draft",
      "subtotal": 1500.00,
      "tax": 0,
      "total": 1500.00,
      "notes": "Compra de suministros Q1",
      "expectedDate": "2026-03-15T00:00:00Z",
      "createdAt": "2026-03-08T10:00:00Z",
      "updatedAt": "2026-03-08T10:00:00Z"
    }
  ],
  "total": 25,
  "limit": 10,
  "offset": 0
}
```

---

### GET /api/admin/purchase-orders/{id}

Obtiene una orden de compra por su ID.

**Path Parameters:**

| Parámetro | Tipo  | Descripción            |
| --------- | ----- | ---------------------- |
| `id`      | `int` | ID de la orden         |

**Response (200):**

```json
{
  "id": 1,
  "supplierId": 5,
  "orderNumber": "PO-2026-0001",
  "status": "sent",
  "subtotal": 1500.00,
  "tax": 0,
  "total": 1500.00,
  "notes": "Compra de suministros Q1",
  "expectedDate": "2026-03-15T00:00:00Z",
  "createdAt": "2026-03-08T10:00:00Z",
  "updatedAt": "2026-03-08T12:00:00Z"
}
```

**Errores:**

| Código | Condición               |
| ------ | ----------------------- |
| 404    | Orden no encontrada     |

---

### PUT /api/admin/purchase-orders/{id}

Actualiza una orden de compra. Solo permitido cuando la orden está en estado `draft`.

**Request Body:** (mismo esquema que POST)

```json
{
  "supplierId": 7,
  "notes": "Nota actualizada",
  "expectedDate": "2026-04-01T00:00:00Z"
}
```

**Response (200):** Objeto `PurchaseOrder` actualizado.

**Errores:**

| Código | Condición                                 |
| ------ | ----------------------------------------- |
| 400    | La orden no está en estado `draft`        |
| 404    | Orden no encontrada                       |
| 422    | Datos de validación inválidos             |

---

### DELETE /api/admin/purchase-orders/{id}

Elimina una orden de compra. Solo permitido cuando la orden está en estado `draft`.

**Response (204):** Sin contenido.

**Errores:**

| Código | Condición                                 |
| ------ | ----------------------------------------- |
| 400    | La orden no está en estado `draft`        |
| 404    | Orden no encontrada                       |

---

### POST /api/admin/purchase-orders/{id}/send

Cambia el estado de la orden de `draft` a `sent`.

**Request Body:** Ninguno.

**Response (200):** Objeto `PurchaseOrder` con `status: "sent"`.

**Errores:**

| Código | Condición                                 |
| ------ | ----------------------------------------- |
| 400    | La orden no está en estado `draft`        |
| 404    | Orden no encontrada                       |

---

### POST /api/admin/purchase-orders/{id}/cancel

Cancela la orden de compra.

**Request Body:** Ninguno.

**Response (200):** Objeto `PurchaseOrder` con `status: "cancelled"`.

**Errores:**

| Código | Condición                                              |
| ------ | ------------------------------------------------------ |
| 400    | La orden está en estado `received` o `cancelled`       |
| 404    | Orden no encontrada                                    |

---

### POST /api/admin/purchase-orders/{id}/receive

Registra la recepción de mercancía. Puede ser parcial o total.

**Request Body:**

```json
{
  "items": [
    {
      "purchaseOrderItemId": 1,
      "quantityReceived": 50,
      "locationId": 10,
      "lotNumber": "LOT-2026-001",
      "serialNumbers": ["SN001", "SN002", "SN003"]
    },
    {
      "purchaseOrderItemId": 2,
      "quantityReceived": 100,
      "locationId": 10,
      "lotNumber": null,
      "serialNumbers": null
    }
  ],
  "notes": "Recibido en buenas condiciones",
  "receivedAt": "2026-03-08T10:30:00Z",
  "supplierInvoiceNumber": "001-001-000000123"
}
```

| Campo                        | Tipo              | Requerido | Validación       |
| ---------------------------- | ----------------- | --------- | ---------------- |
| `items`                      | `array`           | sí        | mínimo 1 ítem    |
| `items[].purchaseOrderItemId`| `int`             | sí        | `>= 1`           |
| `items[].quantityReceived`   | `decimal`         | sí        | `> 0`             |
| `items[].locationId`         | `int \| null`     | no        | `>= 1`           |
| `items[].lotNumber`          | `string \| null`  | no        | max 64 chars     |
| `items[].serialNumbers`      | `string[] \| null`| no        | —                |
| `notes`                      | `string \| null`  | no        | max 1024 chars   |
| `receivedAt`                 | `datetime \| null`| no        | formato ISO 8601 |
| `supplierInvoiceNumber`      | `string \| null`  | no        | max 20 chars (S5.7) |

**Response (200):**

```json
{
  "id": 1,
  "purchaseOrderId": 1,
  "notes": "Recibido en buenas condiciones",
  "receivedAt": "2026-03-08T10:30:00Z",
  "supplierInvoiceNumber": "001-001-000000123",
  "subtotal": 2250.00,
  "tax": 337.50,
  "total": 2587.50,
  "createdAt": "2026-03-08T10:30:00Z"
}
```

**Errores:**

| Código | Condición                                                         |
| ------ | ----------------------------------------------------------------- |
| 400    | La orden está en estado `cancelled` o `received`                  |
| 400    | La cantidad recibida excede la cantidad pendiente de algún ítem   |
| 404    | Orden no encontrada                                               |
| 422    | Datos de validación inválidos                                     |

**Efectos secundarios (automáticos):**
- Se crean movimientos de inventario tipo `IN` por cada ítem recibido, en unidades base:
  `quantityReceived` × el factor de la presentación del ítem (2 cajas de 100 = 200, S5.2)
- Cada movimiento lleva el costo por unidad base de su ítem, `unitCost` / factor de la presentación
  (una caja de 12 a 30,00 pone cada unidad a 2,50; 6 decimales), y recalcula el costo promedio
  ponderado de la ubicación (S5.6). El IVA de compras no entra al costo
- Se actualizan las cantidades de stock en las ubicaciones correspondientes
- Si se proporciona `lotNumber`, se crea o actualiza el lote (también en unidades base)
- Si se proporcionan `serialNumbers`, se registran los números de serie
- El estado de la orden cambia a `partial` o `received` según corresponda
- La recepción guarda su `subtotal`, `tax` y `total`: lo recibido al costo de cada línea, con el
  IVA de su tarifa (S5.7)
- Con un total mayor que 0 abre la cuenta por pagar al proveedor por ese monto, con la factura del
  proveedor y vencimiento en su plazo (`paymentTerms`; sin plazo, el mismo día). Ver
  [payables-spec.md](payables-spec.md)
- Bloquea las líneas de la orden en orden de id, después el stock (los IN) y al final abre la
  cuenta, el mismo orden que la devolución a proveedor

---

### GET /api/admin/purchase-orders/{id}/items

Lista los ítems de una orden de compra.

**Response (200):**

```json
[
  {
    "id": 1,
    "purchaseOrderId": 1,
    "productId": 10,
    "quantityOrdered": 100,
    "quantityReceived": 50,
    "unitCost": 15.00
  },
  {
    "id": 2,
    "purchaseOrderId": 1,
    "productId": 20,
    "quantityOrdered": 200,
    "quantityReceived": 200,
    "unitCost": 8.50
  }
]
```

---

### GET /api/admin/purchase-orders/{id}/receipts

Lista las recepciones de una orden de compra.

**Response (200):**

```json
[
  {
    "id": 1,
    "purchaseOrderId": 1,
    "notes": "Primera entrega parcial",
    "receivedAt": "2026-03-05T10:00:00Z",
    "createdAt": "2026-03-05T10:00:00Z"
  },
  {
    "id": 2,
    "purchaseOrderId": 1,
    "notes": "Entrega final",
    "receivedAt": "2026-03-08T14:00:00Z",
    "createdAt": "2026-03-08T14:00:00Z"
  }
]
```

---

### POST /api/admin/purchase-order-items

Agrega un ítem a una orden de compra. Solo permitido cuando la orden está en estado `draft`.

**Request Body:**

```json
{
  "purchaseOrderId": 1,
  "productId": 10,
  "presentationId": 41,
  "quantityOrdered": 100,
  "unitCost": 15.00
}
```

| Campo             | Tipo      | Requerido | Validación |
| ----------------- | --------- | --------- | ---------- |
| `purchaseOrderId` | `int`     | sí        | `>= 1`    |
| `productId`       | `int`     | sí        | `>= 1`    |
| `presentationId`  | `int`     | no        | `>= 1`, del producto y activa (S5.2); sin ella, la unidad base |
| `quantityOrdered` | `decimal` | sí        | `> 0`, en la presentación |
| `unitCost`        | `number`  | sí        | `>= 0`, de una unidad de la presentación |

**Response (201):**

```json
{
  "id": 1,
  "purchaseOrderId": 1,
  "productId": 10,
  "quantityOrdered": 100,
  "quantityReceived": 0,
  "unitCost": 15.00,
  "presentationId": 41,
  "unitFactor": 100
}
```

**Efectos secundarios:** Los totales de la orden (`subtotal`, `tax`, `total`) se recalculan automáticamente.

**Errores:**

| Código | Condición                                 |
| ------ | ----------------------------------------- |
| 400    | La orden no está en estado `draft`        |
| 404    | Orden o producto no encontrado            |
| 422    | Datos de validación inválidos             |

---

### PUT /api/admin/purchase-order-items/{id}

Actualiza un ítem de orden de compra. Solo permitido cuando la orden está en estado `draft`.

**Request Body:**

```json
{
  "quantityOrdered": 150,
  "unitCost": 14.50
}
```

| Campo             | Tipo      | Requerido | Validación |
| ----------------- | --------- | --------- | ---------- |
| `quantityOrdered` | `decimal` | sí        | `> 0`      |
| `unitCost`        | `number`  | sí        | `>= 0`    |

**Response (200):** Objeto `PurchaseOrderItem` actualizado.

**Efectos secundarios:** Los totales de la orden se recalculan automáticamente.

---

### DELETE /api/admin/purchase-order-items/{id}

Elimina un ítem de orden de compra. Solo permitido cuando la orden está en estado `draft`.

**Response (204):** Sin contenido.

**Efectos secundarios:** Los totales de la orden se recalculan automáticamente.

---

## Devoluciones a proveedor (S5.7)

Mercadería recibida de una orden que vuelve al proveedor (defectuosa, equivocada, de más). Es un
documento con borrador: se arma con líneas de la orden y, al confirmarse, saca el stock y baja lo
que se le debe al proveedor.

### SupplierReturnStatus

| Valor       | Descripción |
|-------------|-------------|
| `draft`     | Borrador: se agregan, cambian y quitan líneas; se puede eliminar |
| `confirmed` | Confirmada: el stock salió y las cuentas por pagar se acreditaron. No se anula |

### SupplierReturn

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | `int` | ID |
| `number` | `string` | `DP-2026-0001`: contador de la empresa (`document_sequences`, `SUPPLIER_RETURN`), asignado al crearse; un borrador eliminado no devuelve su número |
| `supplierId`, `supplierName` | `int`, `string?` | El proveedor de la orden |
| `purchaseOrderId`, `orderNumber` | `int`, `string?` | La orden de la que sale lo devuelto |
| `status` | `SupplierReturnStatus` | |
| `notes` | `string?` | Motivo |
| `supplierCreditNoteNumber` | `string?` | Nota de crédito del proveedor, hasta 20 caracteres; se indica al confirmar |
| `subtotal`, `tax`, `total` | `number` | Lo devuelto al costo y la tarifa de cada línea: lo que el proveedor acredita |
| `creditedAmount` | `number` | Lo que bajó de las cuentas por pagar del proveedor al confirmarse |
| `refundDue` | `number` | `total − creditedAmount`: lo que el proveedor debe reembolsar porque ya se le había pagado |
| `taxes` | `TaxRate[]?` | Base e IVA por tarifa; solo en `GET /{id}` |
| `confirmedAt`, `confirmedBy` | `datetime?`, `string?` | Cuándo y quién (el nombre del token) la confirmó |

### SupplierReturnItem

| Campo | Tipo | Descripción |
|---|---|---|
| `purchaseOrderItemId` | `int` | Línea de la orden (de la misma orden que la devolución) |
| `productId`, `productName`, `productSku` | | Copiados de la línea |
| `presentationId`, `presentationName`, `unitFactor` | | La presentación de la línea: se devuelve en ella |
| `quantity` | `decimal` | En la presentación de la línea, `> 0` |
| `baseQuantity` | `decimal` | `quantity × unitFactor`: lo que sale del stock |
| `unitCost`, `taxCode` | | El costo y la tarifa de la línea de la orden: lo que cobró el proveedor |
| `subtotal`, `taxAmount` | `number` | A precisión completa |
| `locationId` | `int?` | Ubicación de la que sale; sin ella, el stock sin ubicación (como se recibió) |

### Reglas

- Solo una orden con algo recibido sin devolver acepta devoluciones (`PURCHASE_ORDER_NOT_RETURNABLE`),
  en cualquier estado (`partial`, `received`, o `cancelled` después de una recepción parcial).
- Lo devuelto de una línea nunca pasa de lo recibido menos lo ya devuelto (`quantityReturned`):
  - al agregar o cambiar una línea se cuenta lo que el borrador ya toma de ella;
  - al confirmar se comprueba con la línea de la orden bloqueada (`EXCEEDS_RETURNABLE_QUANTITY`).
  Dos borradores que juntos pasan de lo recibido se confirman uno; el otro falla.
- **Confirmar** (`purchase:confirm`):
  1. bloquea la devolución y las líneas de la orden (en orden de id) y suma `quantityReturned`;
  2. crea un movimiento `OUT` por línea (por producto y ubicación), con `referenceType`
     `supplier_return`, al **costo promedio de la ubicación** (S5.6), sin tocar el promedio;
     sin stock disponible, `INSUFFICIENT_STOCK` y nada cambia;
  3. acredita su `total` a las cuentas por pagar abiertas del proveedor: primero las de su orden y
     después las demás, cada grupo de la que vence antes a la que vence después (aplicaciones
     `RETURN`). Lo que no cabe en lo que se debe queda en `refundDue`, sin saldo a favor;
  4. queda en la bitácora (`supplier_return.confirmed`).
- El monto acreditado (el costo que cobró el proveedor) y el valor con que sale el stock (el
  promedio) pueden diferir: el inventario se valora al promedio y la cuenta del proveedor al costo
  de la compra.

### Endpoints

**Base URL:** `/api/admin/supplier-returns` (lectura `purchase:read`, escritura `purchase:write`,
confirmar `purchase:confirm`)

| Método | Ruta | Descripción |
|---|---|---|
| `POST` | `/` | Crear un borrador: `{"purchaseOrderId": 1, "notes": "Golpeados"}` |
| `GET` | `/` | Listar, la más reciente primero; filtros `supplierId`, `purchaseOrderId`, `status`, `limit`, `offset` |
| `GET` | `/{id}` | Detalle con `taxes` |
| `PUT` | `/{id}` | Cambiar `notes` (borrador) |
| `DELETE` | `/{id}` | Eliminar un borrador con sus líneas |
| `POST` | `/{id}/confirm` | Confirmar: `{"supplierCreditNoteNumber": "001-001-000000045"}` (opcional) |
| `GET` | `/{id}/items` | Líneas, con nombre y SKU del producto y la presentación |
| `POST` | `/{id}/items` | Agregar: `{"purchaseOrderItemId": 7, "quantity": 2, "locationId": 4}` |
| `PUT` | `/api/admin/supplier-return-items/{id}` | Cambiar `quantity` y `locationId` (borrador) |
| `DELETE` | `/api/admin/supplier-return-items/{id}` | Quitar una línea (borrador) |

Respuesta de `POST /{id}/confirm`:

```json
{
  "id": 3,
  "number": "DP-2026-0001",
  "supplierId": 10,
  "purchaseOrderId": 1,
  "status": "confirmed",
  "supplierCreditNoteNumber": "001-001-000000045",
  "subtotal": 24.00,
  "tax": 3.60,
  "total": 27.60,
  "creditedAmount": 27.60,
  "refundDue": 0.00,
  "confirmedAt": "2026-11-12T15:30:00",
  "confirmedBy": "Ana Pérez"
}
```

---

## Manejo de Errores

Todas las respuestas de error siguen el formato estándar:

```json
{
  "errors": [
    {
      "code": "INVALID_PURCHASE_ORDER_STATUS",
      "message": "Cannot send a purchase order with status 'cancelled'",
      "detail": "current_status=cancelled, operation=send"
    }
  ],
  "meta": {"requestId": "abc-123-def", "timestamp": "2026-03-08T10:00:00Z"}
}
```

| Código HTTP | `errorCode`        | Casos típicos                              |
| ----------- | ------------------ | ------------------------------------------ |
| 400         | `INVALID_PURCHASE_ORDER_STATUS` | Operación no permitida en el estado actual de la orden |
| 400         | `PRODUCT_INACTIVE` | Agregar a la orden un producto inactivo (lo ya pedido se recibe igual) |
| 400         | `EXCEEDS_PENDING_QUANTITY` | Recibir más unidades de las pendientes |
| 400         | `PURCHASE_ORDER_NOT_RETURNABLE` | Devolución de una orden sin nada recibido por devolver (S5.7) |
| 400         | `EXCEEDS_RETURNABLE_QUANTITY` | Devolver más de lo recibido menos lo ya devuelto (S5.7) |
| 400         | `SUPPLIER_RETURN_ITEM_OUTSIDE_ORDER` | La línea no es de la orden de la devolución |
| 400         | `INVALID_SUPPLIER_RETURN_STATUS` | Editar o confirmar una devolución ya confirmada |
| 400         | `SUPPLIER_RETURN_WITHOUT_ITEMS` | Confirmar una devolución sin líneas |
| 400         | `INSUFFICIENT_STOCK` | La ubicación ya no tiene lo que la devolución saca |
| 409         | `PURCHASE_ORDER_NUMBER_ALREADY_EXISTS` | Número de orden duplicado (creación concurrente) |
| 404         | `NOT_FOUND`        | Orden, ítem, proveedor o producto no existe|
| 422         | `VALIDATION_ERROR` | Campos requeridos faltantes, valores fuera de rango |

---

## Dependencias con Otros Módulos

| Módulo               | Relación                                                           |
| -------------------- | ------------------------------------------------------------------ |
| **Suppliers**        | `supplierId` referencia a un proveedor existente                   |
| **Catalog/Product**  | `productId` referencia a un producto del catálogo                  |
| **Inventory/Location** | `locationId` referencia a una ubicación de almacén (en recepción)|
| **Inventory/Movement** | Al recibir, se crean movimientos tipo `IN` automáticamente       |
| **Inventory/Stock**  | Los movimientos actualizan el stock en las ubicaciones             |
| **Inventory/Lot**    | Si se incluye `lotNumber`, se crea/actualiza el lote               |
| **Inventory/Serial** | Si se incluyen `serialNumbers`, se registran los números de serie  |
| **Payables**         | La recepción abre su cuenta por pagar y la devolución confirmada la acredita (S5.7, `SupplierAccounts`, en la misma transacción) |

---

## Guía de Implementación Frontend

### TypeScript Types

```typescript
type PurchaseOrderStatus = 'draft' | 'sent' | 'partial' | 'received' | 'cancelled';

interface TaxRate {
  taxCode: TaxCode;
  rate: number; // 15
  base: number;
  tax: number;
}

interface PurchaseOrder {
  id: number;
  supplierId: number;
  orderNumber: string;
  status: PurchaseOrderStatus;
  subtotal: number;
  tax: number;
  total: number;
  taxes?: TaxRate[] | null; // solo en GET /{id}
  notes: string | null;
  expectedDate: string | null; // ISO 8601
  createdAt: string | null;
  updatedAt: string | null;
}

interface PurchaseOrderItem {
  id: number;
  purchaseOrderId: number;
  productId: number;
  quantityOrdered: number;
  quantityReceived: number;
  quantityReturned: number;
  unitCost: number;
  taxCode: TaxCode;
  subtotal: number;
  taxAmount: number;
}

interface PurchaseReceipt {
  id: number;
  purchaseOrderId: number;
  notes: string | null;
  receivedAt: string | null;
  supplierInvoiceNumber: string | null;
  subtotal: number;
  tax: number;
  total: number;
  createdAt: string | null;
}

// --- Requests ---

interface CreatePurchaseOrderRequest {
  supplierId: number;
  notes?: string | null;
  expectedDate?: string | null;
}

interface UpdatePurchaseOrderRequest {
  supplierId: number;
  notes?: string | null;
  expectedDate?: string | null;
}

interface CreatePurchaseOrderItemRequest {
  purchaseOrderId: number;
  productId: number;
  quantityOrdered: number;
  unitCost: number;
}

interface UpdatePurchaseOrderItemRequest {
  quantityOrdered: number;
  unitCost: number;
}

interface ReceiveItemRequest {
  purchaseOrderItemId: number;
  quantityReceived: number;
  locationId?: number | null;
  lotNumber?: string | null;
  serialNumbers?: string[] | null;
}

interface CreatePurchaseReceiptRequest {
  items: ReceiveItemRequest[]; // mínimo 1
  notes?: string | null;
  receivedAt?: string | null;
}

// --- Responses ---

interface PaginatedResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

interface ErrorResponse {
  errorCode: string;
  message: string;
  timestamp: string;
  requestId: string;
  detail: unknown | null;
}
```

### Vistas Sugeridas

#### 1. Lista de Órdenes de Compra (`/purchase-orders`)

- **Tabla** con columnas: `orderNumber`, `status` (badge con color), `supplierId` (mostrar nombre del proveedor), `total`, `expectedDate`, `createdAt`
- **Filtros**: por estado (select/tabs), por proveedor (select con búsqueda)
- **Paginación**: controles de página con `limit` y `offset`
- **Acciones por fila**: Ver detalle, Editar (solo draft), Eliminar (solo draft)
- **Botón**: "Nueva Orden de Compra"

**Colores de estado sugeridos:**

| Estado      | Color    |
| ----------- | -------- |
| `draft`     | gris     |
| `sent`      | azul     |
| `partial`   | amarillo |
| `received`  | verde    |
| `cancelled` | rojo     |

#### 2. Detalle/Edición de Orden (`/purchase-orders/{id}`)

**Sección superior - Datos de la orden:**
- Formulario con: proveedor (select), notas (textarea), fecha esperada (datepicker)
- Campos de solo lectura: `orderNumber`, `status`, `subtotal`, `tax`, `total`, `createdAt`, `updatedAt`
- Botones de acción según estado:
  - `draft`: Guardar, Enviar, Cancelar, Eliminar
  - `sent`: Recibir Mercancía, Cancelar
  - `partial`: Recibir Mercancía, Cancelar
  - `received`: Solo lectura
  - `cancelled`: Solo lectura

**Sección de ítems - Tabla de productos:**
- Columnas: producto (nombre), cantidad pedida, cantidad recibida, cantidad pendiente (calculada), costo unitario, subtotal (calculado)
- Si `draft`: botón agregar ítem, editar en línea, eliminar por fila
- Si otro estado: tabla de solo lectura
- Fila de totales al final

**Sección de recepciones (solo si estado != draft):**
- Lista/timeline de recepciones con fecha y notas
- Expandible para ver detalle de ítems recibidos por recepción

#### 3. Modal/Formulario de Agregar Ítem

- Select de producto (con búsqueda)
- Input numérico: cantidad (`>= 1`, entero)
- Input numérico: costo unitario (`>= 0`, decimal)
- Preview del subtotal calculado

#### 4. Modal/Formulario de Recepción de Mercancía (`/{id}/receive`)

- Tabla editable con los ítems pendientes de la orden
- Por cada ítem:
  - Nombre del producto (solo lectura)
  - Cantidad pedida (solo lectura)
  - Cantidad ya recibida (solo lectura)
  - Cantidad pendiente (solo lectura, calculada)
  - Input: cantidad a recibir (validar `>= 1` y `<= cantidadPendiente`)
  - Select: ubicación de destino (opcional, listar ubicaciones del almacén)
  - Input: número de lote (opcional, texto libre max 64 chars)
  - Input: números de serie (opcional, permitir agregar múltiples)
- Textarea: notas de recepción
- Datepicker: fecha de recepción (default: ahora)
- Botón: "Confirmar Recepción"

### Flujos de Usuario

#### Flujo 1: Crear y enviar una orden de compra

1. Usuario navega a `/purchase-orders` → click "Nueva Orden"
2. Selecciona proveedor, opcionalmente agrega notas y fecha esperada → Guardar
3. Sistema crea la orden en `draft` y redirige al detalle
4. Usuario agrega ítems: selecciona productos, cantidades y costos
5. Los totales se recalculan automáticamente con cada ítem agregado/modificado
6. Usuario revisa y click "Enviar" → confirmar en diálogo
7. Estado cambia a `sent`, los ítems ya no son editables

#### Flujo 2: Recibir mercancía (parcial)

1. Usuario abre una orden en estado `sent` o `partial`
2. Click "Recibir Mercancía" → se abre formulario de recepción
3. Sistema muestra los ítems con sus cantidades pendientes
4. Usuario ingresa cantidades recibidas, ubicaciones, lotes y seriales
5. Click "Confirmar Recepción"
6. Si quedan ítems pendientes → estado cambia a `partial`
7. Si todos los ítems están completos → estado cambia a `received`

#### Flujo 3: Cancelar una orden

1. Usuario abre una orden en estado `draft`, `sent` o `partial`
2. Click "Cancelar" → confirmar en diálogo de confirmación
3. Estado cambia a `cancelled`, la orden queda en solo lectura

### Consideraciones UX

- **Confirmaciones**: Siempre mostrar diálogo de confirmación para acciones de envío, cancelación y recepción
- **Validación en tiempo real**: Validar que la cantidad a recibir no exceda la cantidad pendiente antes de enviar
- **Totales en vivo**: Recalcular `subtotal` y `total` en el frontend al agregar/editar/eliminar ítems
- **Estados visuales**: Desactivar campos y ocultar botones de acción según el estado de la orden
- **Carga de datos relacionados**: Al mostrar la orden, cargar en paralelo los ítems (`GET /{id}/items`) y las recepciones (`GET /{id}/receipts`)
- **Formato de moneda**: Mostrar valores monetarios con 2 decimales y símbolo de moneda local
- **Números de serie**: Usar un componente de "tags" o "chips" para agregar/visualizar múltiples números de serie
