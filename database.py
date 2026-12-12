import os
import datetime
import psycopg2
import pytz
from typing import List, Optional

# --- CONFIGURAÇÃO DE FUSO HORÁRIO ---
FUSO_BR = pytz.timezone('America/Sao_Paulo')

def utc_to_br(dt_utc_naive):
    if dt_utc_naive is None:
        return None
    dt_utc_aware = dt_utc_naive.replace(tzinfo=pytz.utc)
    return dt_utc_aware.astimezone(FUSO_BR)

# --- CONEXÃO ---
DATABASE_URL = os.getenv("DATABASE_URL")

def get_db_connection():
    return psycopg2.connect(dsn=DATABASE_URL)

def init_db(default_config):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Tabela para leituras (temperatura, umidade)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS leituras (
            id SERIAL PRIMARY KEY,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            tipo TEXT,
            valor REAL,
            sensor TEXT
        )
    ''')
    
    # Tabela para logs do sistema (V2 com auto-pruning)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS logs_v2 (
            id SERIAL PRIMARY KEY,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            mensagem TEXT
        )
    ''')
    
    # Tabela para configurações
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS configuracoes (
            chave TEXT PRIMARY KEY,
            valor REAL
        )
    ''')

    # Tabela para redes Wi-Fi extras (armazenadas cifradas)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS wifi_redes (
            id SERIAL PRIMARY KEY,
            ssid_hash TEXT UNIQUE NOT NULL,
            payload_cifrado TEXT NOT NULL,
            atualizado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Garante que todas as chaves do default_config existam no banco
    for k, v in default_config.items():
        cursor.execute('INSERT INTO configuracoes (chave, valor) VALUES (%s, %s) ON CONFLICT (chave) DO NOTHING', (k, v))
            
    conn.commit()
    cursor.close()
    conn.close()

def carregar_configuracoes(config_dict):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT chave, valor FROM configuracoes')
    rows = cursor.fetchall()
    
    for row in rows:
        chave = row[0]
        valor = row[1]
        if chave in config_dict:
            config_dict[chave] = valor
            
    cursor.close()
    conn.close()

def salvar_leitura(tipo: str, valor: float, sensor: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('INSERT INTO leituras (tipo, valor, sensor) VALUES (%s, %s, %s)', (tipo, valor, sensor))
    conn.commit()
    cursor.close()
    conn.close()

def salvar_log_db(mensagem: str):
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('INSERT INTO logs_v2 (mensagem) VALUES (%s)', (mensagem,))
        # Limpeza automática: mantém apenas os últimos 500 logs
        cursor.execute('DELETE FROM logs_v2 WHERE id NOT IN (SELECT id FROM logs_v2 ORDER BY id DESC LIMIT 500)')
        conn.commit()
        cursor.close()
    except Exception as e:
        print(f"Erro ao salvar log: {e}")
    finally:
        if conn:
            conn.close()

def atualizar_config_db(configs_para_atualizar, current_config_dict):
    conn = get_db_connection()
    cursor = conn.cursor()
    for k, v in configs_para_atualizar.items():
        if k in current_config_dict:
            try:
                val = float(v)
                cursor.execute('UPDATE configuracoes SET valor = %s WHERE chave = %s', (val, k))
                current_config_dict[k] = val
            except (ValueError, TypeError):
                pass
    conn.commit()
    cursor.close()
    conn.close()

def buscar_logs(limite: int):
    conn = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT mensagem FROM logs_v2 ORDER BY id DESC LIMIT %s', (limite,))
        rows = cursor.fetchall()
        cursor.close()
        
        logs = [row[0] for row in rows] if rows else []
        logs.reverse()
        return logs
    except Exception as e:
        print(f"Erro ao buscar logs: {e}")
        return []
    finally:
        if conn:
            conn.close()

def buscar_dados_grafico(periodo: str, resolucao: int):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Filtro de tempo
    if periodo.endswith('h'):
        horas = int(periodo[:-1])
        data_limite = (datetime.datetime.utcnow() - datetime.timedelta(hours=horas))
    else:
        dias = int(periodo)
        data_limite = (datetime.datetime.utcnow() - datetime.timedelta(days=dias))
    
    # Busca dados
    cursor.execute('''
        SELECT timestamp, tipo, valor, sensor
        FROM leituras
        WHERE timestamp >= %s
        ORDER BY timestamp ASC
    ''', (data_limite,))
    
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    
    labels = []
    temp_ds = []
    temp_dht = []
    hum_dht = []
    
    for i in range(0, len(rows), resolucao):
        row = rows[i]
        ts = row[0]
        tipo = row[1]
        valor = row[2]
        sensor = row[3]
        
        dt = utc_to_br(ts)
        if periodo.endswith('h') or periodo == "1":
            label = dt.strftime('%H:%M')
        else:
            label = dt.strftime('%d/%m %H:%M')
        
        labels.append(label)
        
        if tipo == "temperatura":
            if sensor == "DS18B20":
                temp_ds.append(valor)
                temp_dht.append(None)
                hum_dht.append(None)
            else:
                temp_dht.append(valor)
                temp_ds.append(None)
                hum_dht.append(None)
        else:
            hum_dht.append(valor)
            temp_ds.append(None)
            temp_dht.append(None)

    return {
        "labels": labels,
        "temp_ds": temp_ds,
        "temp_dht": temp_dht,
        "hum_dht": hum_dht
    }


def salvar_wifi_rede(ssid_hash: str, payload_cifrado: str):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO wifi_redes (ssid_hash, payload_cifrado, atualizado_em)
        VALUES (%s, %s, CURRENT_TIMESTAMP)
        ON CONFLICT (ssid_hash) DO UPDATE
        SET payload_cifrado = EXCLUDED.payload_cifrado,
            atualizado_em = CURRENT_TIMESTAMP
    ''', (ssid_hash, payload_cifrado))
    conn.commit()
    cursor.close()
    conn.close()


def listar_wifi_redes():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT id, payload_cifrado FROM wifi_redes ORDER BY id ASC')
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return rows


def remover_wifi_rede(rede_id: int) -> bool:
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM wifi_redes WHERE id = %s', (rede_id,))
    removido = cursor.rowcount > 0
    conn.commit()
    cursor.close()
    conn.close()
    return removido
