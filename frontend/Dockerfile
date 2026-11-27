FROM node:22-alpine AS build
WORKDIR /build
COPY frontend/package*.json ./
RUN if test -f package-lock.json; then npm ci; else npm install --package-lock; fi
COPY frontend/ ./
RUN npm run build
FROM nginxinc/nginx-unprivileged:1.28-alpine
COPY frontend/nginx.conf /etc/nginx/nginx.conf
COPY frontend/csp.mock.conf /etc/nginx/portal/csp.conf
COPY --from=build /build/dist/ /usr/share/nginx/html/
USER 101:101
EXPOSE 8080
ENTRYPOINT ["nginx"]
CMD ["-g","daemon off;"]
