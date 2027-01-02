import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import ProtectedRoute from "./components/ProtectedRoute";
import { AuthProvider } from "./context/AuthContext";
import "./styles.css";

const savedTheme = localStorage.getItem("ai_studio_theme");
document.documentElement.setAttribute(
  "data-theme",
  savedTheme === "light" ? "light" : "dark"
);

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <AuthProvider>
      <ProtectedRoute>
        <App />
      </ProtectedRoute>
    </AuthProvider>
  </React.StrictMode>
);
