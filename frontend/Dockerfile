# Customer chat, agent dashboard and landing page, served by nginx; /api is proxied to Resolve.
# Build from the repository root (the UI imports docs/contracts):
#   docker build -f frontend/Dockerfile .
FROM node:22-alpine AS build
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY docs/contracts /src/docs/contracts
COPY frontend/ ./
RUN npm run build

FROM nginx:1.27-alpine
COPY frontend/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/frontend/dist /usr/share/nginx/html
EXPOSE 8081
