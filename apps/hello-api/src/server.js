import { createApp } from './app.js';

const port = Number(process.env.PORT || 3000);
const server = createApp().listen(port, '0.0.0.0', () => console.log(`hello-api ${process.env.APP_VERSION || 'dev'} ouvindo na porta ${port}`));

for (const sig of ['SIGTERM', 'SIGINT']) {
  process.on(sig, () => server.close(() => process.exit(0)));
}
