/// <reference types="vite/client" />
import type * as React from "react";
import type { MathfieldElement } from "mathlive";

declare global {
  namespace JSX {
    interface IntrinsicElements {
      "math-field": React.DetailedHTMLProps<
        React.HTMLAttributes<MathfieldElement>,
        MathfieldElement
      > & {
        class?: string;
        "math-virtual-keyboard-policy"?: string;
        "smart-mode"?: boolean;
        "read-only"?: boolean;
        value?: string;
      };
    }
  }
}
