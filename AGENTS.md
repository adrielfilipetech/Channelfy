## Server maintenance

For manual Channelfy deployments, run `workdir=$(sh ops/maintenance-dir.sh update)` from the server's project directory and store patches, rollback copies, migration dumps and build logs in "$workdir". Keep scheduled backups in the existing Compose backup directory.
