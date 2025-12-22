⚽ Record Your Goal
Este sistema serve para gravar os últimos segundos de uma partida de futebol através de câmeras de segurança e salvar o vídeo com música e banner de patrocinadores.

📝 O que você vai precisar?
- Um computador com Linux (Ubuntu recomendado).

- Duas câmeras IP que suportem RTSP (comum em câmeras Intelbras, Hikvision, etc).

- Uma conta no Tailscale (para acessar de qualquer lugar).

**🚀 Passo 1:** Preparando o terreno
Abra o terminal do seu computador (aquela telinha preta) e cole os comandos abaixo, um por um:

``` bash
# Instalar o básico
sudo apt update
sudo apt install python3 python3-pip ffmpeg git -y

# Baixar o projeto
git clone https://github.com/seu-usuario/record-your-goal.git
cd record-your-goal

# Instalar as bibliotecas necessárias
pip install fastapi uvicorn pydantic opencv-python PyYAML pyserial
```

**🌐 Passo 2:** Configurando o acesso remoto (Tailscale):

O Tailscale permite que você veja os vídeos pelo celular mesmo longe de casa, sem configurar roteador.

Crie uma conta em tailscale.com.

No terminal do computador do projeto, instale o Tailscale:

```
curl -fsSL https://tailscale.com/install.sh | sh
```

Ative o Tailscale:

```
sudo tailscale up
```

Para remover uma conta Tailscale:

```
sudo tailscale logout
```

Ele vai mostrar um link. Copie esse link, cole no seu navegador e faça login.

Pronto! O computador agora tem um "IP do Tailscale" (ex: 100.x.y.z). Use esse número para acessar o sistema de qualquer lugar.
```
ssh ils3@ip do tailscale
```

**⚙️ Passo 3:** Configurando suas câmeras
Você precisa dizer ao sistema onde estão suas câmeras.

Abra o arquivo **cam_config.yaml**, caso não exista **crie** o arquivo.
```
touch cam_config.yaml # comando para criar o arquivo
nano cam_config.yaml # comando para editar o arquivo
```

Edite os campos:

- **user/password:** Usuário e senha da sua **câmera**.

- **ip_cam_1 / ip_cam_2:** O endereço IP de cada **câmera** na sua rede local.

- **width/height:** Coloque 1280 e 720 para qualidade HD.

**Exemplo de arquivo:**
``` bash
user: admin
password: 1234
ip_cam_1: 192.168.0.1
ip_cam_2: 192.168.0.2
port: 554
width: 1080
height: 720
# resolucao_exemplo: 1920x1080 width x height
# resolucao_exemplo: 1280x720 width x height
# resolucao_exemplo: 720x480 width x height
```


**🎨 Passo 4:** Colocando sua marca
Vá na pasta assets e substitua os arquivos:

- **banner.png:** Coloque a imagem dos seus patrocinadores aqui.

- **music.mp3:** Coloque a música que quer que toque no fundo do vídeo.

**🎮 Passo 5:** Como rodar?
Você precisa abrir duas abas no seu terminal:

- Terminal 1 (O Gravador):

``` bash
python3 capture.py
```
Ele vai ficar monitorando o botão ou o sinal para salvar o lance.

- Terminal 2 (O Servidor para ver os vídeos):

```
python3 server.py
```

Agora abra o app e você conseguirá ver os vídeos caso já existam vídeos.

**💡 Como salvar um gol?**
Existem 2 formas configuradas neste projeto:

- Pelo Botão: Se tiver um Arduino com botão no /dev/ttyUSB0, basta apertar.

- Pelo Comando: No terminal, digite: touch trigger.signal.

**🛠️ Comandos de Emergência (Caso algo pare)**

Se o sistema estiver instalado como serviço, use estes comandos:

- Para reiniciar o sistema de captura:
```
sudo systemctl restart record-capture.service
```

- Para reiniciar o sistema do servidor:
```
sudo systemctl restart record-server.service
```

- Para reinicar ambos:
```
sudo systemctl restart record-capture.service record-server.service
```
- Para ver status:
```
sudo journalctl -u record-capture.service -f
sudo journalctl -u record-server.service -f
```
	
