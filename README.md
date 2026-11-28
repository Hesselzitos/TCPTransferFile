# TCPTransferFile
Código em Python para transferir arquivos por TCP.

## Transferir uma pasta inteira (`FolderTransfer.py`)

Usa só a biblioteca padrão do Python 3. Cada arquivo é verificado com SHA-256 no destino.
Se a conexão cair, rode de novo: os arquivos já corretos são pulados.

No computador que tem os arquivos (servidor):

    python FolderTransfer.py serve "C:\caminho\da\pasta" --port 5000 --token SEGREDO

No computador que recebe (cliente), usando o IP do servidor:

    python FolderTransfer.py fetch 192.168.15.189 --port 5000 --token SEGREDO --dest "C:\destino"

Aviso: não há criptografia. Use só na sua rede local e escolha um token que não seja óbvio.

## Scripts antigos

`FileTransferTCPServer.py` / `FileTransferTCPClient.py`: enviam um único arquivo (o próprio script).
Você precisa colocar o IP e a porta nos arquivos para funcionar.
