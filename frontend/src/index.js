import React from "react";
import ReactDOM from "react-dom/client";
import "@/index.css";

// Pre-Sales at /pre-sale is a product of its own, with its own login: there the code of
// the ERP is not started at all.
let App;
if (/^\/pre-sale(\/|$)/.test(window.location.pathname)) {
  const PreSaleApp = React.lazy(() => import("@/presale/PreSaleApp"));
  App = () => <React.Suspense fallback={null}><PreSaleApp /></React.Suspense>;
} else App = require("@/App").default;

const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
