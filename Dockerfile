# The site and API in one container. The model bundle isn't in git: the build copies it into
# model/ first (see cloudbuild.yaml).

FROM node:22-slim AS site
WORKDIR /site
COPY site/package.json site/package-lock.json ./
RUN npm ci
COPY site/ ./
RUN npm run build -- --outDir /wwwroot

FROM mcr.microsoft.com/dotnet/sdk:10.0 AS api
WORKDIR /src
COPY api/ ./
RUN dotnet publish HousePrices.Api -c Release -o /app

FROM mcr.microsoft.com/dotnet/aspnet:10.0
WORKDIR /app
COPY --from=api /app ./
COPY --from=site /wwwroot ./wwwroot
COPY model/model.onnx model/model.json ./model/
ENV ASPNETCORE_HTTP_PORTS=8080 \
    ModelFolder=/app/model \
    DOTNET_CLI_TELEMETRY_OPTOUT=1
USER $APP_UID
ENTRYPOINT ["dotnet", "HousePrices.Api.dll"]
