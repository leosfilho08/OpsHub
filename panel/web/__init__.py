"""O servidor web do painel, em FastAPI.

- `server.py`: escuta a porta (uvicorn), HTTPS e o tempo máximo de uma conexão parada;
- `gate.py`: a portaria, por onde todo pedido passa: tamanho, limite de pedidos, CSRF, cabeçalhos de segurança e registro de acesso;
- `app.py`: monta a aplicação, confere quem está pedindo e transforma erros em respostas;
- `replies.py`: as respostas (JSON comprimido, imagens, arquivos da interface, cookie da sessão);
- `terminal.py`: o WebSocket do terminal;
- `metrics.py`: a porta separada do Prometheus.

As rotas ficam em `panel/routes/` e não conhecem o FastAPI: recebem o pedido já conferido e chamam o `Panel`."""
