import { createContext, useContext } from "react";
export const ToastContext = createContext(() => {});
/** `toast({ title, text?, tone?: "good" | "bad", to? })` */
export const useToast = () => useContext(ToastContext);
