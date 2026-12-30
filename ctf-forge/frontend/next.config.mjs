const backend = process.env.BACKEND_URL || "http://localhost:8000";
const dev = process.env.NODE_ENV === "development";

/** @type {import('next').NextConfig} */
export default dev
  ? { async rewrites() { return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }]; } }
  // Production is plain static files behind nginx: no Next.js server runs, so its
  // server-side vulnerabilities do not apply.
  : { output: "export" };
