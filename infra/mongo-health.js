try {
    const password = require("fs").readFileSync("/run/secrets/root_password", "utf8").trim();
    const connection = new Mongo("mongodb://administrator:" + encodeURIComponent(password) +
        "@127.0.0.1:27017/admin?directConnection=true");
    const options = connection.getDB("admin").runCommand({getCmdLineOpts:1});
    quit(options.ok && options.parsed.replication.replSet === "rs0" ? 0 : 1);
} catch (_) { quit(1); }
