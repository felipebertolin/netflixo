# Deploy na nuvem (Oracle Cloud Free Tier)

Guia pra deixar a **Minha Netflix** online 24/7 numa VM Linux grátis da Oracle
(Always Free: VM + **10 TB/mês** de banda, suficiente pra streaming de vídeo).

O processo tem 5 partes. Faça na ordem.

> **Importante (limite do IPTV):** seu plano Pollarplay provavelmente permite
> só 1–2 conexões simultâneas. Isso significa que poucas pessoas conseguem
> assistir **ao mesmo tempo** — é limite da sua conta IPTV, não do servidor.

---

## Parte 1 — Criar a conta e a VM

1. Crie a conta em https://www.oracle.com/cloud/free/ (pede cartão só pra
   verificar identidade; o tier **Always Free** não cobra).
2. No painel: **Menu → Compute → Instances → Create Instance**.
3. Configurações:
   - **Image:** Canonical **Ubuntu 22.04** (ou 24.04).
   - **Shape:** clique em *Change Shape* e escolha um **Always Free eligible**:
     - `VM.Standard.A1.Flex` (ARM, até 4 OCPU/24GB — melhor, mas às vezes "out of
       capacity"), ou
     - `VM.Standard.E2.1.Micro` (AMD, 1 OCPU/1GB — sempre disponível, e já basta).
   - **SSH keys:** marque *Generate a key pair for me* e **baixe a chave privada**
     (arquivo `.key`). Guarde com cuidado — é o que te dá acesso à VM.
4. **Create**. Em ~1 min a VM sobe. Anote o **Public IP address**.

➡️ **Volte aqui com o Public IP** que continuamos.

---

## Parte 2 — Liberar as portas (firewall)

A Oracle tem **dois** firewalls. Precisa abrir nos dois.

### 2a. Firewall da nuvem (Security List)
No painel: **Networking → Virtual Cloud Networks → (sua VCN) → Security Lists →
Default Security List → Add Ingress Rules**. Adicione:

| Source CIDR | IP Protocol | Destination Port |
|---|---|---|
| `0.0.0.0/0` | TCP | `80` |
| `0.0.0.0/0` | TCP | `443` |
| `0.0.0.0/0` | TCP | `8000` (só pra teste da Fase 1; pode remover depois) |

### 2b. Firewall do sistema (dentro da VM)
Conecte por SSH (no PowerShell do seu Windows, troque o caminho da chave e o IP):

```powershell
ssh -i C:\caminho\para\sua-chave.key ubuntu@SEU_IP_PUBLICO
```

Já dentro da VM, rode:

```bash
sudo iptables -I INPUT -p tcp --dport 80   -j ACCEPT
sudo iptables -I INPUT -p tcp --dport 443  -j ACCEPT
sudo iptables -I INPUT -p tcp --dport 8000 -j ACCEPT
sudo netfilter-persistent save
```

---

## Parte 3 — Instalar o app na VM

Dentro da VM (via SSH):

```bash
sudo apt update && sudo apt install -y python3 git
git clone https://github.com/felipebertolin/minha-netflix.git
cd minha-netflix
cp config.example.py config.py      # config.py lê tudo das variáveis de ambiente

# arquivo de variáveis com suas credenciais (NÃO vai pro git)
cp deploy/minha-netflix.env.example deploy/minha-netflix.env
nano deploy/minha-netflix.env       # preencha IPTV_*, TMDB_*, ACCESS_PASSWORD
chmod 600 deploy/minha-netflix.env
```

> O `catalog.db` (catálogo, ~38 MB) **não** está no git. Você precisa enviá-lo
> do seu PC pra VM. Veja a Parte 4.

---

## Parte 4 — Enviar o banco de dados (do seu PC pra VM)

O banco fica no seu PC em `data/catalog.db`. Crie a pasta na VM e envie.

**Na VM:**
```bash
mkdir -p ~/minha-netflix/data
```

**No seu PC (PowerShell), na pasta do projeto:**
```powershell
scp -i C:\caminho\para\sua-chave.key data\catalog.db ubuntu@SEU_IP_PUBLICO:/home/ubuntu/minha-netflix/data/
```

(São ~38 MB; leva alguns segundos/minutos dependendo da sua internet.)

---

## Parte 5 — Rodar como serviço (sobe sozinho e reinicia)

Na VM:

```bash
cd ~/minha-netflix
sudo cp deploy/minha-netflix.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now minha-netflix
systemctl status minha-netflix --no-pager     # deve aparecer "active (running)"
```

### Teste (Fase 1 — HTTP direto pelo IP)
Abra no navegador (PC ou celular):

```
http://SEU_IP_PUBLICO:8000
```

Vai pedir usuário/senha (o `ACCESS_USER`/`ACCESS_PASSWORD` que você definiu).
Teste tocar um filme. **Se o vídeo rodar, o deploy funcionou.** 🎉

> Ver logs em tempo real: `journalctl -u minha-netflix -f`
> Reiniciar após mudar algo: `sudo systemctl restart minha-netflix`

---

## Parte 6 (opcional, recomendado) — Link bonito com HTTPS

Pelo IP cru fica "Não seguro" e a senha trafega sem criptografia. Pra um link
decente e seguro:

1. **Domínio grátis:** crie um em https://www.duckdns.org (ex:
   `minhanetflix.duckdns.org`) e aponte pro **Public IP** da VM.
2. **Instalar o Caddy** (HTTPS automático) na VM:
   ```bash
   sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
   curl -1sLf 'https://dl.cloudflare.com/...'   # veja https://caddyserver.com/docs/install
   sudo apt update && sudo apt install -y caddy
   ```
   (Siga as instruções oficiais em https://caddyserver.com/docs/install — seção
   "Debian, Ubuntu, Raspbian".)
3. **Configurar:** edite `deploy/Caddyfile`, troque `SEU_DOMINIO.duckdns.org`
   pelo seu domínio, e aplique:
   ```bash
   sudo cp deploy/Caddyfile /etc/caddy/Caddyfile
   sudo systemctl restart caddy
   ```
4. **Fechar o app pro mundo** (só o Caddy fala com ele): em
   `deploy/minha-netflix.env` troque pra `HOST=127.0.0.1`, depois
   `sudo systemctl restart minha-netflix`. Pode remover a regra da porta 8000.

Pronto: acesse **https://minhanetflix.duckdns.org** — esse é o link que você
compartilha (com a senha).

---

## Atualizar depois (quando eu mexer no código)

```bash
cd ~/minha-netflix && git pull && sudo systemctl restart minha-netflix
```
