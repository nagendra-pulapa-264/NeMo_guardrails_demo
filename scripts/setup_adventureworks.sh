#!/usr/bin/env bash
# Start SQL Server 2025 in Docker (inside WSL), restore AdventureWorksDW2025.bak,
# and create a READ-ONLY login for the prototype. Safe to re-run.
#
# Run from Windows PowerShell:
#   wsl -d Ubuntu -- bash "/mnt/c/Users/nagpu/OneDrive/Desktop/Guardrails_prototype/scripts/setup_adventureworks.sh"
set -euo pipefail

BAK_WIN_PATH="${BAK_PATH:-/mnt/c/Users/nagpu/Downloads/AdventureWorksDW2025.bak}"
CONTAINER=aw-mssql
IMAGE=mcr.microsoft.com/mssql/server:2025-latest
DB=AdventureWorksDW2025
SA_PASSWORD="${SA_PASSWORD:-Guardrails!Sa2025}"
RO_USER=vanna_ro
RO_PASSWORD="${RO_PASSWORD:-Guardrails!Ro2025}"
SQLCMD="/opt/mssql-tools18/bin/sqlcmd -S localhost -U sa -P $SA_PASSWORD -C -b"

[ -f "$BAK_WIN_PATH" ] || { echo "Backup not found: $BAK_WIN_PATH"; exit 1; }

if ! docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
  echo ">> Creating container $CONTAINER ($IMAGE)"
  docker run -d --name "$CONTAINER" --restart unless-stopped \
    -e ACCEPT_EULA=Y -e MSSQL_PID=Developer -e "MSSQL_SA_PASSWORD=$SA_PASSWORD" \
    -p 1433:1433 -v aw-mssql-data:/var/opt/mssql "$IMAGE"
else
  docker start "$CONTAINER" >/dev/null
fi

echo ">> Waiting for SQL Server to accept connections..."
for i in $(seq 1 60); do
  if docker exec "$CONTAINER" $SQLCMD -Q "SELECT 1" >/dev/null 2>&1; then break; fi
  sleep 3
  [ "$i" = 60 ] && { docker logs --tail 30 "$CONTAINER"; echo "SQL Server did not start"; exit 1; }
done

EXISTS=$(docker exec "$CONTAINER" $SQLCMD -h -1 -W -Q "SET NOCOUNT ON; SELECT COUNT(*) FROM sys.databases WHERE name='$DB'" | tr -d '[:space:]')
if [ "$EXISTS" != "1" ]; then
  echo ">> Copying backup into container"
  docker exec -u 0 "$CONTAINER" mkdir -p /var/opt/mssql/backup
  docker cp "$BAK_WIN_PATH" "$CONTAINER:/var/opt/mssql/backup/$DB.bak"
  docker exec -u 0 "$CONTAINER" chown -R mssql /var/opt/mssql/backup

  echo ">> Reading logical file names"
  FILES=$(docker exec "$CONTAINER" $SQLCMD -h -1 -W -s '|' \
    -Q "SET NOCOUNT ON; RESTORE FILELISTONLY FROM DISK='/var/opt/mssql/backup/$DB.bak'" \
    | awk -F'|' 'NF>2 {print $1"|"$3}')
  MOVES=""
  while IFS='|' read -r logical type; do
    [ -z "$logical" ] && continue
    ext=$([ "$type" = "L" ] && echo "ldf" || echo "mdf")
    MOVES="$MOVES, MOVE '$logical' TO '/var/opt/mssql/data/${logical}.$ext'"
  done <<< "$FILES"

  echo ">> Restoring $DB"
  docker exec "$CONTAINER" $SQLCMD -Q \
    "RESTORE DATABASE [$DB] FROM DISK='/var/opt/mssql/backup/$DB.bak' WITH REPLACE, RECOVERY$MOVES"
else
  echo ">> Database $DB already restored"
fi

echo ">> Ensuring read-only login '$RO_USER'"
docker exec "$CONTAINER" $SQLCMD -d "$DB" -Q "
IF NOT EXISTS (SELECT 1 FROM sys.server_principals WHERE name='$RO_USER')
  CREATE LOGIN [$RO_USER] WITH PASSWORD='$RO_PASSWORD', DEFAULT_DATABASE=[$DB], CHECK_POLICY=OFF;
IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name='$RO_USER')
  CREATE USER [$RO_USER] FOR LOGIN [$RO_USER];
ALTER ROLE db_datareader ADD MEMBER [$RO_USER];
ALTER ROLE db_denydatawriter ADD MEMBER [$RO_USER];
REVOKE CONTROL FROM [$RO_USER];  -- DENY CONTROL would also deny CONNECT
DENY ALTER, EXECUTE, CREATE TABLE, CREATE VIEW, CREATE PROCEDURE, CREATE FUNCTION TO [$RO_USER];
"

echo ">> Tables in $DB:"
docker exec "$CONTAINER" $SQLCMD -d "$DB" -h -1 -W -Q \
  "SET NOCOUNT ON; SELECT TABLE_SCHEMA + '.' + TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_TYPE='BASE TABLE' ORDER BY 1"

echo
echo "Done. Connection URL for .env:"
echo "  DATABASE_URL=mssql+pymssql://$RO_USER:<RO_PASSWORD>@localhost:1433/$DB"
