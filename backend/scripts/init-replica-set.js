// Roda antes dos demais scripts de /docker-entrypoint-initdb.d (ordem alfabética:
// é montado como 00-init-replica-set.js). Com --replSet, o Mongo só aceita escrita
// depois que o replica set é iniciado; sem isso o seed (init-db.js) falha com
// "not primary". O membro é anunciado como localhost:27017 (o servidor temporário
// do entrypoint só escuta em localhost); por isso os clientes conectam com
// directConnection=true. O healthcheck do serviço faz o mesmo para volumes já
// existentes, onde os scripts de init não rodam.
try {
  rs.status();
} catch (e) {
  rs.initiate({ _id: 'rs0', members: [{ _id: 0, host: 'localhost:27017' }] });
}

const limite = Date.now() + 60000;
while (!db.hello().isWritablePrimary) {
  if (Date.now() > limite) throw new Error('Replica set não ficou primário em 60 s');
  sleep(500);
}
