# Deploy บน Azure VM

รันทั้ง stack บนเครื่องเดียว มี Caddy รับ HTTPS อยู่ข้างหน้า และเปิดสู่อินเทอร์เน็ตแค่พอร์ต 80, 443 กับ 22 (SSH) ขั้นตอนฝั่ง VM ใช้กับ VPS เจ้าอื่นที่เป็น Ubuntu ได้เหมือนกัน

**สถานะ (2026-12-27):** ยังไม่ได้เปิดจริง ตั้งใจเปิดตอนจะใส่ผลงานในพอร์ต เพื่อไม่ให้เครดิตฟรีหมดไปก่อน เมื่อถึงตอนนั้น

1. เช็กราคาและเงื่อนไขเครดิตอีกครั้ง เพราะตัวเลขในหน้านี้เป็นของวันที่ข้างบน
2. ทำตามขั้นที่ 1 ถึง 3 เครดิตมีอายุ 12 เดือนนับจากวันสมัคร จึงยังไม่ต้องสมัครล่วงหน้า
3. เปลี่ยนบรรทัด "ยังไม่มีเซิร์ฟเวอร์สาธารณะ" ใน `README.md` เป็นลิงก์จริง
4. ส่งรหัสเข้าเว็บให้คนดูพอร์ตโดยตรง เช่นใส่ในเรซูเม่ อย่าเขียนไว้ใน repo เพราะเป็น public และคนที่มีรหัสลบตอนได้
5. push โค้ดชุดที่จะเปิดใช้ขึ้น GitHub ก่อน เพราะ PyMuPDF เป็น AGPL-3.0 คนที่ใช้เว็บต้องหาโค้ดได้ ลิงก์ท้ายหน้าเว็บชี้ไปที่ repo นี้

**ค่าใช้จ่าย** (ราคาสิงคโปร์จาก [Azure Retail Prices](https://prices.azure.com/api/retail/prices) เมื่อ 2026-12-27) เปิดตลอดราว \$40 ต่อเดือน คือเครื่อง 2 vCPU / 4 GB \$34.50, ดิสก์ \$2.40 และ IP \$3.65 เครดิต \$100 ของ Azure for Students จึงอยู่ได้ราว 2 เดือนครึ่ง ถ้าปิดเครื่องตอนไม่ใช้จะเหลือแค่ค่าดิสก์กับ IP ราว \$6 ต่อเดือน

## 1. เตรียมก่อนสร้างเครื่อง

- สมัคร [Azure for Students](https://azure.microsoft.com/en-us/free/students) ด้วยอีเมลมหาวิทยาลัย
- ขอโดเมนฟรี 1 ปีจาก [GitHub Student Pack](https://education.github.com/pack) เช่น `.me` หรือ `.tech` แล้วปิดการต่ออายุอัตโนมัติ
- สร้างคีย์ SSH บนเครื่องตัวเองด้วย `ssh-keygen -t ed25519` แล้วคัดลอกข้อความในไฟล์ `.pub`

ชื่อฟรีของ Azure แบบ `<ชื่อ>.southeastasia.cloudapp.azure.com` ใช้แทนโดเมนได้ แต่ใช้โควตาใบรับรองของ Let's Encrypt ร่วมกับลูกค้า Azure คนอื่น บางช่วงจึง[ขอใบรับรองไม่ผ่าน](https://community.letsencrypt.org/t/rate-limit-issue-with-cloudapp-azure-com/217156)

## 2. สร้างเครื่อง

เปิด Cloud Shell แบบ Bash ใน [Azure Portal](https://portal.azure.com) แล้วรัน

```bash
az group create -n podthai -l southeastasia
az vm create -g podthai -n podthai --image Ubuntu2404 --size Standard_B2als_v2 \
  --storage-sku StandardSSD_LRS --admin-username azureuser \
  --ssh-key-values "ssh-ed25519 AAAA..."
az vm open-port -g podthai -n podthai --port 80,443
az vm show -d -g podthai -n podthai --query publicIps -o tsv
```

ถ้าขึ้น `RequestDisallowedByAzure` แปลว่าบัญชีนักศึกษาใช้ภูมิภาคนี้ไม่ได้ ดูภูมิภาคที่ใช้ได้ที่ Policy → Assignments → Allowed resource deployment regions แล้วเปลี่ยน `southeastasia`

จากนั้นตั้ง DNS ของโดเมนเป็น A record ชี้ไปที่ IP จากบรรทัดสุดท้าย และรอให้ `nslookup <โดเมน>` ตอบ IP นั้นก่อนไปขั้นที่ 3 ไม่งั้น Caddy จะขอใบรับรองไม่ผ่าน

## 3. ติดตั้งและเปิดระบบ

```bash
ssh azureuser@<IP>
sudo mkdir -p /etc/docker && echo '{"log-driver":"local"}' | sudo tee /etc/docker/daemon.json   # จำกัดขนาด log
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER" && exit
```

ต่อ SSH เข้าไปใหม่ แล้วแก้ `PODTHAI_DOMAIN` เป็นโดเมนของตัวเองก่อนรัน

```bash
git clone https://github.com/dechatorn-L/thai-paper-podcast.git && cd thai-paper-podcast
umask 077
cat > .env <<END
COMPOSE_FILE=docker-compose.yml:docker-compose.observability.yml:docker-compose.vps.yml
PODTHAI_DOMAIN=podthai.me
APP_PASSWORD=$(openssl rand -hex 12)
RSS_FEED_TOKEN=$(openssl rand -hex 16)
POSTGRES_PASSWORD=$(openssl rand -hex 16)
GRAFANA_PASSWORD=$(openssl rand -hex 12)
S3_ACCESS_KEY_ID=podthai
S3_SECRET_ACCESS_KEY=$(openssl rand -hex 20)
END
docker compose up -d --build
grep APP_PASSWORD .env
```

เปิด `https://<โดเมน>` แล้วใส่รหัสจากบรรทัดสุดท้าย (ชื่อผู้ใช้ใส่อะไรก็ได้) ถ้ายังเปิดไม่ได้ ดูสาเหตุด้วย `docker compose logs caddy`

`COMPOSE_FILE` ทำให้ทุกคำสั่ง `docker compose` บนเครื่องนี้ใช้ครบสามไฟล์ อย่าลบออก เพราะถ้าไม่มี `docker-compose.vps.yml` พอร์ต 8000 กับ 8080 จะเปิดออกมาโดยไม่ผ่าน HTTPS

## 4. ใช้งานและดูแล

| ต้องการ | คำสั่ง | รันที่ไหน |
| :--- | :--- | :--- |
| ดู Grafana ที่ `http://localhost:3000` | `ssh -L 3000:localhost:3000 azureuser@<โดเมน>` | เครื่องตัวเอง |
| อัปเดตเวอร์ชัน | `git pull && docker compose up -d --build` | VM |
| ปิดเครื่องเพื่อหยุดค่าเครื่อง | `az vm deallocate -g podthai -n podthai` | Cloud Shell |
| เปิดเครื่องอีกครั้ง ระบบขึ้นเอง | `az vm start -g podthai -n podthai` | Cloud Shell |
| ลบทุกอย่างรวมตอนที่สร้างไว้ | `az group delete -n podthai` | Cloud Shell |

สั่งปิดจากในเครื่องด้วย `sudo shutdown` ไม่หยุดค่าเครื่อง ต้องใช้ `az vm deallocate`

## 5. ขีดจำกัดที่เปิดไว้

- ผู้ใช้หนึ่ง IP สร้างได้ 10 ตอนต่อชั่วโมง รวมการแก้สคริปต์แล้วสร้างเสียงใหม่ คนที่ใช้เน็ตมหาวิทยาลัยเดียวกันอาจนับเป็น IP เดียว ปรับที่ `MAX_JOBS_PER_HOUR_PER_IP` ใน `.env`
- PDF ไฟล์ละไม่เกิน 40 หน้า ปรับที่ `MAX_PDF_PAGES`
- `/metrics` จากอินเทอร์เน็ตต้องใส่รหัส ส่วน Prometheus อ่านจากในเครือข่าย Docker ได้ตามเดิม
- ทุกคนใช้รหัสเดียวกัน และคนที่มีรหัสลบตอนของคนอื่นได้
