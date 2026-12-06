FROM node:22-alpine

WORKDIR /app
# Exact versions from package-lock.json (Baileys is pinned; no "latest" on rebuild).
COPY package.json package-lock.json ./
RUN npm ci --omit=dev --no-audit --no-fund
COPY index.js .

CMD ["node", "index.js"]
