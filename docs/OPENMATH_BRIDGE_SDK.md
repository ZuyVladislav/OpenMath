# OpenMath Open Core Plugin SDK & Local Bridge API (`v1.0.0`)

OpenMath provides a vendor-neutral, Apache-2.0 licensed **Plugin SDK** and **Local Bridge REST/JSON API** for connecting external CAD/CAE systems, parametric scripts, and custom desktop add-ins without embedding proprietary Windows COM dependencies into the open-source core.

## Open Core Boundary

- **Open Source (`Apache-2.0`):**
  - Custom engineering function plugins (`openmath.plugins`).
  - Versioned Local Bridge REST/JSON contract (`/api/bridge/info`, `/api/bridge/sync`, `/api/plugins`).
  - Python SDK (`openmath.bridge_sdk.LocalBridgeClient`) and TypeScript/JS SDK (`web/src/bridgeClient.ts`).
  - Open CAD connectors (`json-manifest`, `freecad-open`, `openscad-open`, CSV/XLSX tables).
- **External / Commercial Add-ons:**
  - Any proprietary live CAD COM bridge runs as an **external client** speaking `/api/bridge/sync` over localhost HTTP/JSON, keeping the OpenMath core cross-platform and clean.

## REST Endpoints

| Method & Path | Purpose |
|---|---|
| `GET /api/bridge/info` | Protocol version, `open_core` flag, registered connectors, and active plugin count. |
| `POST /api/bridge/sync` | Inject typed input parameters (with physical units), evaluate the worksheet, and return recalculated outputs. |
| `GET /api/plugins` | List all currently registered OpenMath user plugin functions. |

## Python SDK Example

```python
from openmath.bridge_sdk import BridgeParameter, LocalBridgeClient

client = LocalBridgeClient("http://127.0.0.1:8000")
print(client.info()["protocol_version"])

res = client.sync(
    client_name="freecad-connector",
    parameters=[BridgeParameter(name="L", value=6.0, unit="m", direction="input")],
    worksheet=my_worksheet,
)
for p in res.parameters:
    print(f"{p.name} = {p.value} {p.unit}")
```

## TypeScript / JavaScript SDK Example

```ts
import { OpenMathBridgeClient } from "./bridgeClient";

const bridge = new OpenMathBridgeClient("http://127.0.0.1:8000");
const info = await bridge.getInfo();
const sync = await bridge.sync([{ name: "q", value: 15, unit: "kN/m", direction: "input" }]);
```
