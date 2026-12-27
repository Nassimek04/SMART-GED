// Mounted secrets only; never print connection strings or passwords.
const fs = require("fs");
const secret = name => fs.readFileSync("/run/secrets/" + name, "utf8").trim();
const name = process.env.SMARTGED_DATABASE;
if (!/^smartged_(dev|demo|test_[a-z0-9]{8,24})$/.test(name)) throw Error("Disallowed database");
const connection = new Mongo("mongodb://administrator:" + encodeURIComponent(secret("root_password")) +
    "@127.0.0.1:27017/admin?directConnection=true");
const admin = connection.getDB("admin");
try { admin.runCommand({replSetGetStatus: 1}); }
catch (e) {
    if (e.code !== 94) throw Error("Replica set status failed");
    admin.runCommand({replSetInitiate: {_id:"rs0", members:[{_id:0, host:"mongo:27017"}]}});
}
let primary = false;
for (let n = 0; n < 120; n++) {
    if (admin.runCommand({hello:1}).isWritablePrimary) {primary=true; break;}
    sleep(500);
}
if (!primary) throw Error("Primary election timed out");
const app = connection.getDB(name);
if (!app.getUser("application"))
    app.createUser({user:"application", pwd:secret("app_password"), roles:[{role:"readWrite",db:name}]});
if (!admin.getUser("backup"))
    admin.createUser({user:"backup", pwd:secret("backup_password"),
        roles:[{role:"backup",db:"admin"},{role:"clusterMonitor",db:"admin"}]});
print("Replica set and scoped identities ready");
