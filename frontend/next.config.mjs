/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: 'standalone',
  serverExternalPackages: ['@mastra/core', 'postgres'],
  async rewrites() {
    const backendUrl = (
      process.env.BACKEND_URL ||
      process.env.INTERNAL_API_BASE_URL ||
      'http://127.0.0.1:8000'
    ).replace(/\/$/, '');
    return [
      {
        source: '/api/:path((?!auth/|qp/|mastra/).*)',
        destination: `${backendUrl}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
