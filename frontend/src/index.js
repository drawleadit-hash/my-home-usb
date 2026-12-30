import React from "react";
import ReactDOM from "react-dom/client";
import "@/index.css";

// Pre-Sales at /pre-sale and SaaS Super Admin at /saas-admin are apps of their own, each
// with its own login: there the code of the ERP is not started at all. So is the Client Portal
// of Client Relations at /client-relations/portal.
// The public site of the Sales product, at /landingpage.
let App;
if (/^\/landingpage(\/|$)/.test(window.location.pathname)) {
  const LandingApp = React.lazy(() => import("@/landing/LandingApp"));
  App = () => <React.Suspense fallback={null}><LandingApp /></React.Suspense>;
} else if (/^\/pre-sale(\/|$)|^\/login\/signup\/?$/.test(window.location.pathname)) {
  // /login/signup is the sign-up page of Pre-Sales, reached from the login page of the ERP.
  const PreSaleApp = React.lazy(() => import("@/presale/PreSaleApp"));
  App = () => <React.Suspense fallback={null}><PreSaleApp /></React.Suspense>;
} else if (/^\/client-relations\/portal(\/|$)/.test(window.location.pathname)) {
  // The Client Portal of Client Relations: the clients of a CRE company, with logins of their own.
  const PortalApp = React.lazy(() => import("@/cre/portal/PortalApp"));
  App = () => <React.Suspense fallback={null}><PortalApp /></React.Suspense>;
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
