# Sales Module — API Specification (Admin, solo lectura)

Specification del módulo de ventas para implementación frontend. Endpoints de consulta (Admin), el reenvío a facturación y la conciliación con faclab-invoicing (S4.3).

Las ventas se crean, cobran, confirman y anulan en el POS (`docs/pos-api-spec.md`): toda venta nace en
una terminal, con su sucursal, punto de emisión y ubicación de stock. En S5.5 (G-34) se decidió dejar
las ventas de administración de solo lectura y borrar los handlers de inventario que esperaban
ventas confirmadas o anuladas aquí, que nunca se ejecutaban y movían stock sin ubicación. La
cotización (`docs/quotes-spec.md`) es el documento de administración que se cobra en el POS. Las
ventas a crédito y su cartera están en `docs/receivables-spec.md`.

---

## 1. Enums

### SaleStatus

| Valor        | Descripción                  |
|--------------|------------------------------|
| `DRAFT`      | Borrador, editable           |
| `CONFIRMED`  | Confirmada, stock descontado |
| `INVOICED`   | Facturada: el SRI autorizó su factura (lo informa faclab-invoicing) |
| `CANCELLED`  | Cancelada                    |

### PaymentStatus

| Valor     | Descripción                   |
|-----------|-------------------------------|
| `PENDING` | Sin pagos registrados, o a crédito sin abonos |
| `PARTIAL` | Pago parcial recibido, o a crédito con una parte pagada o abonada |
| `PAID`    | Pagado completamente; a crédito, cuando su cuenta por cobrar se salda |

### PaymentMethod

`CASH` | `CREDIT_CARD` | `DEBIT_CARD` | `TRANSFER` | `OTHER` | `CREDIT`

`CREDIT` (S5.5) es lo que el cliente queda debiendo: lo cubre su cuenta por cobrar, con el plazo de sus
condiciones de pago (`termDays` del pago). No entra en la caja.

---

## 2. Endpoints

Base URL: `/api/admin/sales`

### 2.1 Listar ventas

```
GET /api/admin/sales?customerId=1&branchId=2&status=DRAFT&limit=20&offset=0
```

| Query Param  | Tipo   | Default | Validación    |
|-------------|--------|---------|---------------|
| customerId  | int    | null    | >= 1          |
| status      | string | null    | SaleStatus    |
| invoiceStatus | string | null  | InvoiceStatus (`PENDING`, `AUTHORIZED`, `REJECTED`, `CREDITED`) |
| branchId    | int    | null    | >= 1, una sucursal a la que el usuario entra |
| limit       | int    | 100     | 1–1000        |
| offset      | int    | 0       | >= 0          |

**Response** `200`:

```json
{
  "data": [
    {
      "id": 1,
      "customerId": 1,
      "shiftId": 4,
      "branchId": 1,
      "emissionPointId": 1,
      "terminalId": 3,
      "quoteId": null,
      "number": "V-001-000123",
      "status": "CONFIRMED",
      "saleDate": "2026-03-08T10:00:00",
      "subtotal": 269.91,
      "tax": 0,
      "discount": 0,
      "total": 269.91,
      "paymentStatus": "PAID",
      "notes": null,
      "createdBy": "admin",
      "createdAt": "2026-03-08T09:50:00",
      "updatedAt": "2026-03-08T10:00:00"
    }
  ],
  "meta": {
    "requestId": "550e8400-e29b-41d4-a716-446655440000",
    "timestamp": "2026-03-08T10:05:00",
    "pagination": { "total": 50, "limit": 20, "offset": 0 }
  }
}
```

**Sucursales (QA FQA-H-23).** Un usuario limitado a algunas sucursales solo ve las ventas de ellas, aquí y en
el resto de esta sección: sin `branchId` la lista trae las de todas las suyas, otra sucursal responde
`403 BRANCH_ACCESS_DENIED`, y el detalle, los ítems, los pagos o el reenvío de una venta de otra sucursal
responden `404 NOT_FOUND`, como si no existiera. Las ventas sin sucursal (anteriores a S2.6) solo las ve quien
entra a todas. Igual que los turnos, las devoluciones y las cotizaciones.

---

### 2.2 Obtener venta por ID

```
GET /api/admin/sales/{sale_id}
```

**Response** `200`:

```json
{
  "data": {
    "id": 1,
    "customerId": 1,
    "shiftId": 4,
    "branchId": 1,
    "emissionPointId": 1,
    "terminalId": 3,
    "number": "V-001-000123",
    "status": "CONFIRMED",
    "saleDate": "2026-03-08T10:00:00",
    "subtotal": 269.91,
    "tax": 0,
    "discount": 0,
    "total": 269.91,
    "paymentStatus": "PAID",
    "notes": null,
    "createdBy": "admin",
    "createdAt": "2026-03-08T09:50:00",
    "updatedAt": "2026-03-08T10:00:00"
  },
  "meta": {
    "requestId": "uuid",
    "timestamp": "2026-03-08T10:05:00"
  }
}
```

Las ventas las crea el POS en una terminal (S2.6): `branchId`, `emissionPointId` y `terminalId` son los
de la terminal, y `number` es el correlativo de la sucursal (`V-` + código de establecimiento + seis
dígitos), asignado al confirmar y que se conserva aunque la venta se cancele. Son `null` en los
borradores (`number`) y en las ventas anteriores a S2.6. Desde S2.8 el seed crea sus ventas en la
terminal de la matriz, con sucursal, punto de emisión y número.

`quoteId` (S5.4) es la cotización que la venta cobró en el POS, con sus mismos ítems (una venta por
cotización); `null` en las demás. Ver [quotes-spec.md](quotes-spec.md).

**Error** `404`:

```json
{
  "errors": [{ "code": "NOT_FOUND", "message": "Sale not found", "field": null }],
  "meta": { "requestId": "uuid", "timestamp": "..." }
}
```

---

### 2.3 Listar items de una venta

```
GET /api/admin/sales/{sale_id}/items
```

**Response** `200`:

```json
{
  "data": [
    {
      "id": 1,
      "saleId": 1,
      "productId": 5,
      "quantity": 3,
      "unitPrice": 29.99,
      "discount": 10,
      "subtotal": 80.97
    },
    {
      "id": 2,
      "saleId": 1,
      "productId": 8,
      "quantity": 2,
      "unitPrice": 49.99,
      "discount": 0,
      "subtotal": 99.98
    }
  ],
  "meta": { "requestId": "uuid", "timestamp": "..." }
}
```

---

### 2.4 Listar pagos de una venta

```
GET /api/admin/sales/{sale_id}/payments
```

**Response** `200`:

```json
{
  "data": [
    {
      "id": 1,
      "saleId": 1,
      "amount": 150.00,
      "amountTendered": 160.00,
      "change": 10.00,
      "paymentMethod": "CASH",
      "paymentDate": "2026-03-08T10:00:00",
      "reference": "REF-001",
      "notes": null,
      "createdAt": "2026-03-08T10:00:00"
    },
    {
      "id": 2,
      "saleId": 1,
      "amount": 119.91,
      "amountTendered": 119.91,
      "change": 0,
      "paymentMethod": "CREDIT_CARD",
      "paymentDate": "2026-03-08T10:02:00",
      "reference": null,
      "notes": "Pago restante",
      "createdAt": "2026-03-08T10:02:00"
    }
  ],
  "meta": { "requestId": "uuid", "timestamp": "..." }
}
```

`amount` es lo aplicado a la venta, `amountTendered` lo que entregó el cliente y `change` el vuelto
(solo en efectivo): `amountTendered = amount + change` (ver «Pagos» en la sección de reglas). Un pago
`CREDIT` trae `termDays`, los días de plazo del cliente (nulo en los demás).

---

### 2.5 Reenviar una venta a facturación

```
POST /api/admin/sales/{sale_id}/request-invoice
```

Permiso: `sale:write`. Vuelve a publicar la venta en `sales.confirmed` (mismo mensaje, `event_id` nuevo) para cuando su factura nunca llegó a faclab-invoicing o el SRI la rechazó y ya se corrigieron los datos (por ejemplo, la cédula del cliente). No mueve inventario.

faclab-invoicing ignora el reenvío si la venta ya tiene una factura en curso (pendiente o en proceso), así que reenviar de más no duplica facturas. Si ya la autorizó, vuelve a publicar `InvoiceAuthorized` (S4.3): la venta que sigue `PENDING` en el core es una cuyo resultado se perdió, y el reenvío lo repite. Las facturas que esperan la configuración fiscal o un reintento del SRI no necesitan reenvío: se reanudan solas en faclab-invoicing.

El mensaje dice quién emite y desde dónde (`sales.confirmed` v1): la empresa, su RUC, el establecimiento y la dirección de la sucursal de la venta y su punto de emisión. faclab-invoicing factura con el perfil fiscal, el certificado y el secuencial de esa empresa, establecimiento y punto de emisión.

Solo ventas `CONFIRMED`; en otro estado responde `400 INVALID_SALE_STATUS`. Una venta sin punto de emisión (anterior a S2.6) no se puede facturar: `400 SALE_WITHOUT_EMISSION_POINT`. Si `KAFKA_ENABLED` está apagado responde `400 INVOICING_DISABLED`. Sus pagos se vuelven a aplicar al total, así que los `pagos` de la factura suman el total; una venta confirmada antes de S3.3 sin cubrirlo responde `400 INSUFFICIENT_PAYMENT`. Con el mensaje en el outbox, la factura queda pendiente desde ese momento (`invoiceRequestedAt`; `INVOICE_IN_PROGRESS` al cancelar) y se resuelve su discrepancia `confirmed_without_result` (2.6), si la tenía. Queda en la bitácora de auditoría (`sale.invoice_requested`, con `invoice_status`, `invoice_id` e `invoice_rejection_reason` antes y después).

**Response** `202`: la venta (mismo formato que 2.2).

### 2.6 Conciliación con faclab-invoicing (S4.3)

Una tarea del worker (`invoice_reconciliation`) compara las ventas con el estado de facturación que el core ya recibió (`invoice_status`, `invoiceRequestedAt`) y abre una **discrepancia** por cada venta que necesita que alguien la mire. No consulta a faclab-invoicing: la web muestra lo que facturación tiene de cada venta con `GET /api/invoices/by-sale/:saleId` de facturación.

| Tipo (`kind`) | Cuándo se abre | Cuándo se cierra sola |
|---|---|---|
| `confirmed_without_result` | Venta `CONFIRMED` con punto de emisión que sigue `PENDING` `INVOICE_RECONCILIATION_PENDING_MINUTES` (30) después de enviarse (`invoiceRequestedAt`), o que nunca se envió (`invoiceStatus` null, Kafka apagado al confirmarla) desde su `saleDate`. La revisa la tarea cada `INVOICE_RECONCILIATION_INTERVAL_SECONDS` (300) | Al reenviarla (en la misma transacción), al llegar su resultado (autorizada o rechazada) o al anularse; la tarea cierra las que quedan |
| `authorized_on_cancelled` | faclab-invoicing informa `InvoiceAuthorized` de una venta ya `CANCELLED` (antes se descartaba con `invoice_not_applied`) | Nunca: hay que anular la factura con nota de crédito (S4.5) y marcarla revisada |

Estados: `open` → `reviewed` (un usuario la marca) o `resolved` (la condición desapareció). Una venta tiene a lo sumo una discrepancia sin resolver por tipo (índice único parcial), así que una revisada no se vuelve a abrir mientras siga atrasada; una venta que se atrasa otra vez después de resolverse abre una nueva. La tarea solo corre con `KAFKA_ENABLED` y se apaga con `INVOICE_RECONCILIATION_ENABLED=false`; publica el gauge `faclab.reconciliation.discrepancies` (abiertas por tipo, de todas las empresas).

Qué hacer con cada una (vista "Requieren atención" de faclab-web):

- Facturación no tiene la venta (el mensaje se perdió) o se la rechazó: **reenviar** (2.5).
- Facturación la tiene en curso con un problema (SRI caído, configuración incompleta): reintentarla en facturación, o marcarla revisada mientras se resuelve.
- Facturación ya la autorizó pero la venta sigue `PENDING` (se perdió el resultado): reenviar, y facturación vuelve a publicarlo.
- `authorized_on_cancelled`: **pedir su nota de crédito** (abajo). Se resuelve sola cuando el SRI la
  autoriza. A consumidor final no se puede (`FINAL_CONSUMER_CREDIT_NOTE_NOT_ALLOWED`): se revisa a mano
  con el contador.

#### Nota de crédito de una venta anulada (S4.5)

`POST /api/admin/invoice-discrepancies/{id}/credit-note` (`sale:write`, auditada
`credit_note.requested`). Cuerpo: `{ "reason": "..." }`, obligatorio, hasta 300 caracteres. Acredita
toda la factura: el stock y el dinero ya volvieron al anular la venta. Responde `201` con la nota
(`CreditNote` de `docs/pos-api-spec.md`). La discrepancia la muestra en `creditNote`, y `sale.customerId`
nulo dice que es a consumidor final.

| Error | HTTP | Cuándo |
|---|---|---|
| `CREDIT_NOTE_NOT_APPLICABLE` | 409 | Otro tipo de discrepancia, resuelta o sin factura |
| `FINAL_CONSUMER_CREDIT_NOTE_NOT_ALLOWED` | 409 | Factura a consumidor final |
| `CREDIT_NOTE_ALREADY_REQUESTED` | 409 | Ya tiene la suya: se vuelve a pedir esa |
| `INVOICING_DISABLED`, `CREDIT_NOTES_DISABLED` | 400 | Kafka o las notas de crédito apagados |

#### Volver a pedir una nota de crédito (S4.5)

`POST /api/admin/credit-notes/{id}/request-again` (`sale:write`, auditada
`credit_note.requested_again`), sin cuerpo. Para una `REJECTED` (faclab-invoicing emite otra, con otro
número) o una `PENDING` cuyo resultado no llega (si ya la autorizó, vuelve a publicarlo). Una autorizada
responde `409 CREDIT_NOTE_ALREADY_AUTHORIZED`.

#### Listar discrepancias

```
GET /api/admin/invoice-discrepancies?status=open&kind=confirmed_without_result&saleId=12&branchId=2&limit=50&offset=0
```

Permiso: `sale:read`. Solo las de la empresa del token, las más antiguas primero.

**Sucursales (QA FQA-H-30).** Como la lista de ventas (2.1): un usuario limitado a algunas sucursales solo ve
las discrepancias de las ventas de ellas, sin `branchId` las de todas las suyas, y otra sucursal responde
`403 BRANCH_ACCESS_DENIED`. Marcar revisada, pedir la nota de crédito de una venta anulada o pedirla otra vez
para una venta de otra sucursal responden `404 NOT_FOUND`. La cifra «Ventas sin factura autorizada» del
Inicio (`GET /api/admin/dashboard`, `uninvoicedSales`) también cuenta solo las de sus sucursales.

| Query Param | Tipo | Default | Validación |
|---|---|---|---|
| status | string | `open` | `open`, `reviewed`, `resolved` |
| kind | string | null | `confirmed_without_result`, `authorized_on_cancelled` |
| saleId | int | null | >= 1 |
| branchId | int | null | >= 1, una sucursal a la que el usuario entra |
| limit | int | 50 | 1–500 |
| offset | int | 0 | >= 0 |

**Response** `200` (paginado):

```json
{
  "data": [
    {
      "id": 7,
      "kind": "confirmed_without_result",
      "status": "open",
      "saleId": 501,
      "invoiceId": null,
      "detectedAt": "2026-10-29T10:40:00",
      "resolvedAt": null,
      "reviewedAt": null,
      "reviewedByName": null,
      "reviewNote": null,
      "sale": {
        "id": 501,
        "number": "V-001-000501",
        "status": "CONFIRMED",
        "total": 11.5,
        "branchId": 1,
        "saleDate": "2026-10-29T10:00:00",
        "invoiceStatus": "PENDING",
        "invoiceRequestedAt": "2026-10-29T10:00:00"
      }
    }
  ],
  "meta": { "requestId": "...", "timestamp": "...", "pagination": { "total": 1, "limit": 50, "offset": 0 } }
}
```

#### Marcar revisada

```
POST /api/admin/invoice-discrepancies/{id}/review
{ "note": "El SRI está caído, facturación la reintenta sola" }
```

Permiso: `sale:write`. `note` es opcional (hasta 500 caracteres); quien la revisa sale del token. Solo una discrepancia `open`: si no, `409 INVOICE_DISCREPANCY_NOT_OPEN`. Queda en la bitácora (`invoice_discrepancy.reviewed`). **Response** `200`: la discrepancia.

---

## 3. Formato de respuestas

### Envelope estándar

Todas las respuestas usan un envelope con `data` y `meta`:

```typescript
// Respuesta de un solo recurso
interface DataResponse<T> {
  data: T;
  meta: { requestId: string; timestamp: string };
}

// Respuesta de lista
interface ListResponse<T> {
  data: T[];
  meta: { requestId: string; timestamp: string };
}

// Respuesta paginada
interface PaginatedDataResponse<T> {
  data: T[];
  meta: {
    requestId: string;
    timestamp: string;
    pagination: { total: number; limit: number; offset: number };
  };
}

// Respuesta de error
interface ErrorResponse {
  errors: Array<{ code: string; message: string; field: string | null }>;
  meta: { requestId: string; timestamp: string };
}
```

### Convenciones

- Todos los campos JSON usan **camelCase**.
- Los campos `Decimal` se serializan como **números JSON** (no strings).
- Los campos `datetime` se serializan como strings ISO 8601.

---

## 4. Tipos TypeScript (referencia frontend)

```typescript
// Enums
type SaleStatus = "DRAFT" | "CONFIRMED" | "INVOICED" | "CANCELLED";
type PaymentStatus = "PENDING" | "PARTIAL" | "PAID";
type InvoiceStatus = "PENDING" | "AUTHORIZED" | "REJECTED";
type PaymentMethod = "CASH" | "CREDIT_CARD" | "DEBIT_CARD" | "TRANSFER" | "OTHER" | "CREDIT";

// Entidades
interface Sale {
  id: number;
  customerId: number;
  shiftId: number | null;
  branchId: number | null;
  emissionPointId: number | null;
  terminalId: number | null;
  quoteId: number | null;
  number: string | null;
  status: SaleStatus;
  saleDate: string | null;
  subtotal: number;
  tax: number;
  discount: number;
  total: number;
  paymentStatus: PaymentStatus;
  notes: string | null;
  createdBy: string | null;
  invoiceStatus: InvoiceStatus | null; // null: nunca se envió a facturación
  invoiceId: string | null; // última factura con resultado en faclab-invoicing
  invoiceRejectionReason: string | null; // mensajes del SRI, mientras está REJECTED
  invoiceRequestedAt: string | null; // último envío a facturación (al confirmar o reenviar)
  createdAt: string;
  updatedAt: string | null;
}

interface SaleItem {
  id: number;
  saleId: number;
  productId: number;
  productName: string | null;
  productSku: string | null;
  presentationId: number | null;   // presentación vendida (S5.2); null antes, en unidades base
  presentationName: string | null; // "Caja x100", o el nombre de la unidad en la base
  quantity: number;                // en su presentación
  unitFactor: number;              // unidades base de una de su presentación
  baseQuantity: number;            // quantity × unitFactor: lo que movió el stock
  unitPrice: number;               // de una unidad de su presentación
  discount: number;
  subtotal: number;
}

interface Payment {
  id: number;
  saleId: number;
  amount: number;          // aplicado a la venta
  amountTendered: number;  // entregado por el cliente
  change: number;          // vuelto, solo en efectivo
  paymentMethod: PaymentMethod;
  paymentDate: string | null;
  reference: string | null;
  notes: string | null;
  termDays: number | null; // plazo de un pago CREDIT (S5.5)
  createdAt: string;
}

// Query params (para listar ventas)
interface SaleQueryParams {
  customerId?: number;
  status?: SaleStatus;
  invoiceStatus?: InvoiceStatus;
  limit?: number;  // default: 100, max: 1000
  offset?: number; // default: 0
}

// Conciliación (S4.3)
type DiscrepancyKind = "confirmed_without_result" | "authorized_on_cancelled";
type DiscrepancyStatus = "open" | "reviewed" | "resolved";

interface InvoiceDiscrepancy {
  id: number;
  kind: DiscrepancyKind;
  status: DiscrepancyStatus;
  saleId: number;
  invoiceId: string | null; // la factura que informó facturación, si hay
  detectedAt: string;
  resolvedAt: string | null;
  reviewedAt: string | null;
  reviewedByName: string | null;
  reviewNote: string | null;
  sale: {
    id: number;
    number: string | null;
    status: SaleStatus;
    total: number;
    branchId: number | null;
    saleDate: string | null;
    invoiceStatus: InvoiceStatus | null;
    invoiceRequestedAt: string | null;
  } | null;
}
```

---

## 5. Manejo de errores

| Código            | HTTP | Descripción                        |
|-------------------|------|------------------------------------|
| `NOT_FOUND`       | 404  | Venta no encontrada                |
| `VALIDATION_ERROR`| 422  | Query params inválidos             |
| `INVALID_SALE_STATUS` | 400 | Reenvío a facturación de una venta que no está `CONFIRMED` |
| `INVOICING_DISABLED`  | 400 | Reenvío a facturación con `KAFKA_ENABLED` apagado |
| `SALE_WITHOUT_EMISSION_POINT` | 400 | Reenvío (o confirmación con Kafka activo) de una venta sin punto de emisión, anterior a S2.6 |
| `INVOICE_DISCREPANCY_NOT_OPEN` | 409 | Marcar revisada una discrepancia que ya está revisada o resuelta |

### Estructura de error

```json
{
  "errors": [
    {
      "code": "NOT_FOUND",
      "message": "Sale not found",
      "field": null
    }
  ],
  "meta": {
    "requestId": "550e8400-e29b-41d4-a716-446655440000",
    "timestamp": "2026-03-08T10:00:00"
  }
}
```

---

## 6. Cálculos (referencia)

Estos cálculos los hace el backend. Se documentan para que el frontend pueda mostrar o verificar los valores.

### Subtotal de item

```
item.subtotal = (unitPrice × quantity) × (1 - discount / 100)
```

Ejemplo: unitPrice=100, quantity=2, discount=10 → `(100 × 2) × (1 - 0.10) = 180`

Con presentaciones (S5.2) la fórmula no cambia: `quantity` y `unitPrice` son de la presentación (2 cajas
a 4,50 = 9,00) y el stock baja `baseQuantity` (200 unidades). La factura lleva esa cantidad y ese
precio, y el nombre de la presentación en la descripción de la línea ("Tornillo 1/2 (Caja x100)").

### Totales de venta

```
item.taxAmount = item.subtotal × tasa del taxCode / 100          (precisión completa)

sale.subtotal = redondear(Σ item.subtotal)
sale.discount = redondear(subtotal × discountValue / 100)        (discountType = PERCENTAGE)
              = min(redondear(discountValue), subtotal)          (discountType = AMOUNT)
factor        = (subtotal - discount) / subtotal
sale.tax      = Σ por taxCode de redondear(Σ item.taxAmount del código × factor)
sale.total    = subtotal - discount + tax
```

`redondear` es a centavos con la mitad hacia arriba (`round_money` en `src/shared/domain/money.py`). Los items guardan sus montos con precisión completa; solo se redondean los totales de la venta, así que `total` es exactamente `subtotal - discount + tax`.

El descuento global se prorratea sobre la base imponible de cada item, porque el IVA se calcula sobre el precio menos los descuentos que constan en la factura (art. 59 de la LORTI). `item.taxAmount` guarda el IVA del item antes del descuento global. El IVA se redondea por código (como `totalConImpuestos` en la factura electrónica) y el desglose del recibo usa los mismos montos, de modo que suma exactamente `sale.tax`.

Ejemplo: un item de 100 con IVA 15% y descuento global del 10% → descuento 10, IVA 15% de 90 = 13,50, total 103,50.

Ejemplo de redondeo: 3 × 0,15 con IVA 15% → subtotal 0,45, IVA 0,0675 → 0,07, total 0,52.

El descuento global hoy se aplica desde el POS (`POST /api/pos/sales/{id}/discount` o `discountType`/`discountValue` en `POST /api/pos/sales/quick`).

### Payment status

```
total_paid = Σ payment.amount          (lo aplicado, sin el vuelto)
if total_paid == 0:        PENDING
elif total_paid < total:   PARTIAL
else:                      PAID
```

`total_paid` y `total` se comparan redondeados al centavo. En una venta a crédito, `total_paid` es el
total menos el saldo de su cuenta por cobrar (S5.5).

### Pagos: aplicado, entregado y vuelto (S3.3)

El monto que se envía al registrar un pago (`POST /api/pos/sales/{id}/payments`, `payments[]` de la
venta rápida) es **lo que entrega el cliente**, redondeado al centavo. El core lo aplica así
(`Sale.take_payment` y `Sale.settle` en `src/sales/domain/entities.py`):

```
adeudado = total - Σ aplicado por los pagos anteriores
aplicado = min(entregado, adeudado)
vuelto   = entregado - aplicado
```

- Solo el efectivo puede superar lo adeudado; el resto es el vuelto. Otro medio de pago que lo supera,
  o un pago que llega con la venta ya cubierta, responde `400 PAYMENT_EXCEEDS_BALANCE`.
- Una venta `CANCELLED` o `INVOICED` no recibe pagos: `400 SALE_NOT_PAYABLE`.
- **Confirmar exige cobertura**: al confirmar, los pagos se vuelven a aplicar en el orden en que se
  registraron sobre el total final (los ítems de un borrador pueden cambiar después de cobrar) y deben
  cubrirlo; si no, `400 INSUFFICIENT_PAYMENT`. La venta queda `PAID`.
- **Ventas a crédito (S5.5)**: un pago `CREDIT` cubre lo que el cliente queda debiendo, dentro de su
  cupo (`CREDIT_LIMIT_EXCEEDED`), y abre su cuenta por cobrar en la misma transacción. Se aplica como
  cualquier medio que no es efectivo (sin vuelto, sin pasar lo que se debe) y no se acepta a
  consumidor final (`CREDIT_CUSTOMER_REQUIRED`). La venta queda `PENDING` o `PARTIAL` y su estado de
  pago sigue al saldo de la cuenta: `PAID` cuando se salda con abonos o devoluciones. Reenviarla a
  facturación no lo cambia. Detalle en `docs/receivables-spec.md`.
- Lo aplicado es lo que cuenta en la caja (resumen, X, Z, por medio de pago, cierre de turno) y lo que
  viaja a facturación: la suma de los pagos de `sales.confirmed` es igual al total de la venta.
- Los pagos anteriores a S3.3 guardaban lo entregado: la migración `f19314b5842a` pasó el excedente de
  las ventas pagadas de más (de sus pagos en efectivo, el último primero) al vuelto.

### Anulación y factura (S3.3, S3.4)

- `invoiceStatus` (`sales.invoice_status`) es la factura electrónica de la venta:
  - `PENDING` desde que el mensaje `sales.confirmed` de la venta entra al outbox, al confirmar con
    Kafka encendido o al reenviar (`invoiceRequestedAt` dice cuándo). La respuesta del confirm, de la
    venta rápida y del reenvío ya lo muestra. Si sigue así más de 30 minutos, la conciliación abre
    una discrepancia (2.6).
  - `REJECTED` cuando faclab-invoicing informa `InvoiceRejected`, con `invoiceRejectionReason` (los
    mensajes del SRI, campo `reason` de `invoices` v1) e `invoiceId`.
  - `AUTHORIZED` cuando informa `InvoiceAuthorized`: la venta pasa a `INVOICED`.
  - `CREDITED` cuando sus notas de crédito acreditan toda la factura (S4.5): se devolvió todo y cada
    nota está autorizada, o la factura de una venta anulada tiene la suya. La venta no cambia de
    estado, así que cajas y reportes siguen contando lo que devolvieron sus devoluciones.
  - `null` si nunca se envió (Kafka apagado, o ventas anteriores a S3.3). Las facturadas antes de S3.4
    quedaron en `AUTHORIZED` con la migración.
- Reenviar una venta rechazada la deja en `PENDING` otra vez y borra el motivo, pero conserva
  `invoiceId`. Así, si Kafka repite el rechazo de esa factura después del reenvío, se ignora y no deja
  como rechazada la factura nueva.
- Una venta `CONFIRMED` con la factura pendiente no se cancela: `400 INVOICE_IN_PROGRESS`. Con la
  factura rechazada, o sin enviar (Kafka apagado o ventas anteriores a S3.3), se cancela como antes.
- Una venta `INVOICED` no se cancela: `400 CREDIT_NOTE_REQUIRED`. Se anula con una devolución total
  en el POS (`docs/pos-api-spec.md`, 3), que genera la nota de crédito (S4.5).
- Una venta a crédito se cancela solo si su cuenta por cobrar no bajó (queda `CANCELLED`); con abonos
  o devoluciones acreditadas responde `400 RECEIVABLE_HAS_PAYMENTS` (S5.5).

### Montos

El dinero se guarda como `numeric(18, 6)`: hasta 999.999.999.999,999999 por campo (antes de S3.3,
`numeric(12, 6)`, con tope de 999.999,99). Las APIs de administración y POS lo envían como número JSON;
los mensajes de Kafka (`contracts/`) y la API pública (S6.x) lo envían como texto decimal.
