import React from "react";
import ReactDOM from "react-dom/client";
import "@/index.css";

// The SaaS web app and the single-company ERP are built separately. Only one of the
// two lines below ends up in a build.
const App = process.env.REACT_APP_SAAS === "true" ? require("@/saas/SaasApp").default : require("@/App").default;

const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
