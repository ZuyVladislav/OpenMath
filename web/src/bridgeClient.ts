/**
 * OpenMath Local Bridge SDK (TypeScript/JavaScript client, Apache-2.0).
 *
 * Connects external web/desktop tools and CAD connectors to a running OpenMath
 * Local Bridge API (`/api/bridge/*` and `/api/plugins`).
 */

import { withAuthHeaders } from "./api";

export const BRIDGE_PROTOCOL_VERSION = "1.0.0";

export interface BridgeParameter {
  name: string;
  value: number | string | unknown[];
  unit?: string;
  direction?: "input" | "output" | "inout";
  comment?: string;
}

export interface BridgeConnectorInfo {
  id: string;
  name: string;
  kind: "cad" | "cae" | "plm" | "spreadsheet" | "custom";
  protocol_version: string;
  capabilities: string[];
  endpoint: string;
  description: string;
}

export interface BridgeInfoResponse {
  protocol_version: string;
  open_core: boolean;
  connectors: BridgeConnectorInfo[];
  plugins_count: number;
}

export interface BridgeSyncResponse {
  protocol_version: string;
  ok: boolean;
  client_name: string;
  parameters: BridgeParameter[];
  errors: string[];
  elapsed_ms: number;
}

export class OpenMathBridgeClient {
  private readonly baseUrl: string;

  constructor(baseUrl = "http://127.0.0.1:8000") {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
  }

  async getInfo(): Promise<BridgeInfoResponse> {
    const res = await fetch(`${this.baseUrl}/api/bridge/info`, {
      headers: withAuthHeaders(),
    });
    if (!res.ok) throw new Error(`Bridge info failed: HTTP ${res.status}`);
    return (await res.json()) as BridgeInfoResponse;
  }

  async listPlugins(): Promise<{ plugins: Array<Record<string, unknown>> }> {
    const res = await fetch(`${this.baseUrl}/api/plugins`, {
      headers: withAuthHeaders(),
    });
    if (!res.ok) throw new Error(`Plugins list failed: HTTP ${res.status}`);
    return (await res.json()) as { plugins: Array<Record<string, unknown>> };
  }

  async sync(
    parameters: BridgeParameter[],
    worksheet?: Record<string, unknown>,
    clientName = "js-bridge-sdk"
  ): Promise<BridgeSyncResponse> {
    const res = await fetch(`${this.baseUrl}/api/bridge/sync`, {
      method: "POST",
      headers: withAuthHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        protocol_version: BRIDGE_PROTOCOL_VERSION,
        client_name: clientName,
        parameters,
        worksheet: worksheet ?? null,
      }),
    });
    if (!res.ok) throw new Error(`Bridge sync failed: HTTP ${res.status}`);
    return (await res.json()) as BridgeSyncResponse;
  }
}
