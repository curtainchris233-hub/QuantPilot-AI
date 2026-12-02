/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: 'standalone',
  serverExternalPackages: ['@mastra/core', 'postgres'],
  async rewrites() {
    return [
      {
        source: '/api/:path((?!auth/|qp/|mastra/|cron/).*)',
        destination: '/api/qp/:path*',
      },
    ];
  },
};

export default nextConfig;
