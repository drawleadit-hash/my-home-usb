import React from "react";
import ReactDOM from "react-dom/client";
import "@/index.css";

// Pre-Sales at /pre-sale and SaaS Super Admin at /saas-admin are apps of their own, each
// with its own login: there the code of the ERP is not started at all.
// The public site of the Sales product, at /landingpage.
let App;
if (/^\/landingpage(\/|$)/.test(window.location.pathname)) {
  const LandingApp = React.lazy(() => import("@/landing/LandingApp"));
  App = () => <React.Suspense fallback={null}><LandingApp /></React.Suspense>;
} else if (/^\/pre-sale(\/|$)/.test(window.location.pathname)) {
  const PreSaleApp = React.lazy(() => import("@/presale/PreSaleApp"));
  App = () => <React.Suspense fallback={null}><PreSaleApp /></React.Suspense>;
} else if (/^\/saas-admin(\/|$)/.test(window.location.pathname)) {
  const SaasAdminApp = React.lazy(() => import("@/saasadmin/SaasAdminApp"));
  App = () => <React.Suspense fallback={null}><SaasAdminApp /></React.Suspense>;
} else App = require("@/App").default;

const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
