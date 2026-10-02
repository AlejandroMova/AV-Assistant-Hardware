"use client";

import { useEffect } from "react";

// createUser pasa el error en ?error=; ya pintado, se quita de la URL para que
// refrescar no lo vuelva a mostrar.
export function ClearErrorParam() {
  useEffect(() => {
    window.history.replaceState(null, "", window.location.pathname);
  }, []);
  return null;
}
