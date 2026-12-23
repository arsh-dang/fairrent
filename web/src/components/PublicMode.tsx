"use client";

// Whether this is the public demo (SPEC 15). The server reads it and hands it down.
import { createContext, type ReactNode, useContext } from "react";

const Context = createContext(false);

export function PublicMode({ value = true, children }: { value?: boolean; children: ReactNode }) {
  return <Context.Provider value={value}>{children}</Context.Provider>;
}

export const usePublic = () => useContext(Context);
