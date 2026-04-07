import type { NextConfig } from "next";
import path from "path";

const nextConfig: NextConfig = {
  // Pin the tracing root so Next.js doesn't infer a parent directory
  // (avoids spaces-in-path leaking into chunk filenames)
  outputFileTracingRoot: path.resolve(__dirname),
};

export default nextConfig;
