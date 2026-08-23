FROM node:22-alpine AS dependencies
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts

FROM node:22-alpine AS builder
WORKDIR /app
ARG HIDEVIDEO_API_ORIGIN=http://local-web:8000
ENV NEXT_TELEMETRY_DISABLED=1 HIDEVIDEO_API_ORIGIN=$HIDEVIDEO_API_ORIGIN
COPY --from=dependencies /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22-alpine AS runtime
WORKDIR /app
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=3000
RUN addgroup -g 1001 -S hidevideo && adduser -S hidevideo -u 1001 -G hidevideo
COPY --from=builder --chown=hidevideo:hidevideo /app/.next/standalone ./
COPY --from=builder --chown=hidevideo:hidevideo /app/.next/static ./.next/static
USER hidevideo
EXPOSE 3000
CMD ["node", "server.js"]
