FROM node:22-alpine

RUN apk add --no-cache git

WORKDIR /app
COPY package.json .
RUN npm install --omit=dev --no-audit --no-fund
COPY index.js .

CMD ["node", "index.js"]
