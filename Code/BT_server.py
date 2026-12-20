import bluetooth
import time

ble = bluetooth.BLE()
ble.active(True)

pending_command="none"
NET_NAME=""
NET_PWD=""
rx_buffer=""
last_rx_time = 0
message_ready = False
#UPD_SERVER="192.168.178.27" # local server running on Mac
UPD_SERVER="marcostf.pythonanywhere.com"
UPD_ENDPOINT="update"
UPD_PORT=80 # use 8000 for local server
LOCAL_IP='0.0.0.0'
# manifest will be available at http://<UPD_SERVER>/<UPD_ENDPOINT>/manifest.json
# files will be available at http://<UPD_SERVER>/<UPD_ENDPOINT>/app.py
# and http://<UPD_SERVER>/<UPD_ENDPOINT>/BT_server.py

HOST_NAME=""
HOST_IP=""

# BLE IRQ event numbers
_IRQ_CENTRAL_CONNECT = 1
_IRQ_CENTRAL_DISCONNECT = 2
_IRQ_GATTS_WRITE = 3


# Nordic UART-style UUIDs
UART_SERVICE_UUID = bluetooth.UUID(
    "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
)

UART_TX_UUID = bluetooth.UUID(
    "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"
)

UART_RX_UUID = bluetooth.UUID(
    "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"
)


UART_TX = (
    UART_TX_UUID,
    bluetooth.FLAG_READ | bluetooth.FLAG_NOTIFY,
)

UART_RX = (
    UART_RX_UUID,
    bluetooth.FLAG_WRITE,
)

UART_SERVICE = (
    UART_SERVICE_UUID,
    (
        UART_TX,
        UART_RX,
    ),
)


((tx_handle, rx_handle),) = ble.gatts_register_services(
    (UART_SERVICE,)
)


connection = None


def ble_irq(event, data):
    global connection
    global rx_buffer, last_rx_time

    if event == _IRQ_CENTRAL_CONNECT:

        conn_handle, addr_type, addr = data

        connection = conn_handle

        print("BLE client connected")


    elif event == _IRQ_CENTRAL_DISCONNECT:

        conn_handle, addr_type, addr = data

        print("BLE client disconnected")

        connection = None

        # Start advertising again
        advertise()


    elif event == _IRQ_GATTS_WRITE:
        conn_handle, value_handle = data

        if value_handle == rx_handle:
            value = ble.gatts_read(rx_handle)

            try:
                chunk = value.decode("utf-8")

                print("Received chunk:", chunk)

                rx_buffer += chunk
                last_rx_time = time.ticks_ms()

#                 # Process complete messages
#                 rx_buffer=rx_buffer.replace(";","\n")
#                 while "\n" in rx_buffer:
#                     message, rx_buffer = rx_buffer.split("\n", 1)
# 
#                     message = message.strip()
# 
#                     if message:
#                         print("Complete message:", message)
#                         process_command(message)

            except Exception as e:
                print("BLE RX error:", e)

def check_received_message(timeout_ms=1000):
    global rx_buffer
    global last_rx_time

    if not rx_buffer:
        return None

    elapsed = time.ticks_diff(
        time.ticks_ms(),
        last_rx_time
    )

    if elapsed >= timeout_ms:
        message = rx_buffer.strip()
        rx_buffer = ""

        return message

    return None

def send_message(message):
    if connection is None:
        print("No BLE client connected")
        return False

    try:
        data = message.encode("utf-8")

        ble.gatts_write(
            tx_handle,
            data
        )

        ble.gatts_notify(
            connection,
            tx_handle
        )

        print("Sent:", message)
        return True

    except Exception as e:
        print("BLE send error:", e)
        return False


def process_command(command):
    global pending_command, NET_NAME, NET_PWD, AUTO_UPD, UPD_SERVER, HOST_NAME, HOST_IP 

    command = command.strip()

    if command == "STATUS":
        print("Status requested")
        send_message("READY")

    elif command == "LOCAL_IP":
        print(f"IP requested: {LOCAL_IP}")
        send_message(LOCAL_IP)

    elif command == "SW_VER":
        try:
            from current_version import LOCAL_VERSION
        except:
            LOCAL_VERSION = "0.0.1"
        print(f"SW_VER requested: {LOCAL_VERSION}")
        send_message(LOCAL_VERSION)

    elif command.startswith("NET_NAME"):
        parts = command.split(" ", 1)
        if len(parts) == 2:
            NET_NAME = parts[1].strip()
            print(f"NET_NAME set to {NET_NAME}")
            send_message("ACK")
        else:
            send_message("ERR")

    elif command.startswith("NET_PWD"):
        parts = command.split(" ", 1)
        if len(parts) == 2:
            NET_PWD = parts[1].strip()
            print(f"NET_PWD set to {NET_PWD}")
            send_message("ACK")
        else:
            send_message("ERR")
    elif command == "ADD_CREDENTIALS":
        print("Add Credentials command")
        send_message("Add_credentials ok")
        pending_command="add_credentials"
        
    elif command == "RESCAN":
        print("Rescan command")
        send_message("Rescan")
        pending_command="rescan"
        
    elif command.startswith("AUTO_UPD"):
        parts = command.split(" ", 1)
        if len(parts) == 2:
            AUTO_UPD = parts[1].strip()
            print(f"AUTO_UPD set to {AUTO_UPD}")
            send_message("ACK")

    elif command.startswith("CHECK_UPDATE"):
        print(f"Update request received")
        pending_command="check_update"
        send_message("ACK")

    elif command.startswith("UPD_SERVER"):
        parts = command.split(" ", 1)
        if len(parts) == 2:
            UPD_SERVER = parts[1].strip()
            print(f"UPD_SERVER set to {UPD_SERVER}")
            send_message("ACK")

    elif command.startswith("UPD_ENDPOINT"):
        parts = command.split(" ", 1)
        if len(parts) == 2:
            UPD_ENDPOINT = parts[1].strip()
            print(f"UPD_ENDPOINT set to {UPD_ENDPOINT}")
            send_message("ACK")

    elif command.startswith("UPD_PORT"):
        parts = command.split(" ", 1)
        if len(parts) == 2:
            UPD_PORT = int(parts[1].strip())
            print(f"UPD_PORT set to {UPD_PORT}")
            send_message("ACK")

    elif command.startswith("HOST_NAME"):
        parts = command.split(" ", 1)
        if len(parts) == 2:
            HOST_NAME = parts[1].strip()
            print(f"HOST_NAME set to {HOST_NAME}")
            send_message("ACK")

    elif command.startswith("HOST_IP"):
        parts = command.split(" ", 1)
        if len(parts) == 2:
            HOST_IP = parts[1].strip()
            print(f"HOST_IP set to {HOST_IP}")
            send_message("ACK")

    else:
        print("Unknown command:", command)
        send_message("Unknown command")        

def advertise(name=b"SmartPump"):

    #name = b"SmartPump"

    payload = bytearray(
        b"\x02\x01\x06" +
        bytes((len(name) + 1, 0x09)) +
        name
    )

    ble.gap_advertise(
        500_000,
        adv_data=payload
    )

    print(f"Advertising as {name}")
    

# use
'''
ble.irq(ble_irq)
advertise()

while True:
    time.sleep(1)
'''