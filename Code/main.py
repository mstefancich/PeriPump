import socket
import network
import time
from machine import Pin, PWM

import ujson
import urequests

import _thread

# import BLE support code
from BT_server import ble, ble_irq, advertise
import BT_server # needed to access the mutable element BT_server.pending_command

# updater
import updater

# loads the current software version and sets it as default if not found
try:
    from current_version import LOCAL_VERSION
except:
    LOCAL_VERSION = "0.0.1"

print(f"Current Software version: {LOCAL_VERSION}")

"""
Here we control a stepper motor directly via STEP/DIR pins of an A4899 driver
The whole system is powered via USB-C at 20V, the RPI Pico W is powered via a step down converter to 5V
that also powers the logic part of the stepper driver

The physical connections are as follows:
Driver line	Pico W line	Pico physical pin
EN    GPIO_11    15
MS1   GPIO_10    14
MS2   GPIO_07    10
MS3   GPIO_06    09
RST   GPIO_05    07
SLP   GPIO_04    06
STEP  GPIO_03    05
DIR   GPIO_02    04

"""

WIFI_CONFIG_FILE = "wifi_config.json"

led = Pin("LED", mode=Pin.OUT) # used as a visual indicator with the same value of pin0
neg_EN= Pin(11, mode=Pin.OUT)
MS1= Pin(10, mode=Pin.OUT)
MS2= Pin(7, mode=Pin.OUT)
MS3= Pin(6, mode=Pin.OUT)
neg_RST= Pin(5, mode=Pin.OUT)
neg_SLP= Pin(4, mode=Pin.OUT)
STEP= Pin(3, mode=Pin.OUT) # step pins (200 steps/round if full step
DIR= Pin(2, mode=Pin.OUT) # used to control the pump rotation direction

# initial state definition
PUMP_SPEED=60 # RPM
PUMP_STATE="OFF"
PUMP_DIRECTION="FORWARD"

# sets initial states
# sets 16/th step motion (16*200 steps/rootation)
MS1.on()
MS2.on()
MS3.on() 
neg_EN.off() # the logic line is negate
neg_RST.on() # the logic pin is negated
neg_SLP.off() # the logic pin is negated, we start in sleep mode, no current through the motor
DIR.on()
STEP.off()
led.on()
#pwm = PWM(STEP, freq=3200, duty_u16=0) # leaves STEP pin always low (to define the pwm variable)
pwm=PWM(STEP)


def SPEED_to_FREQ(PumpSpeed):
    return(int(3200*PUMP_SPEED/60.0)) # 3200 is for the 1/16th step setting



# loads the local page content
page = open("main.html", "r")
html = page.read()
page.close()

# --- notify loop ---
# async def notify_loop():
#     # Get Pico's IP
#     my_ip = wlan.ifconfig()[0]
# 
#     # Format the request URL
#     url = f"http://raspberrypi2b.local/cgi-bin/notify.py?msg=CallFromPump&ip={my_ip}"
# 
#     import urequests  # import here to avoid issues on boot
#     while True:
#         try:
#             response = urequests.get(url)
#             print("Response code:", response.status_code)
#             response.close()
# 
#             if 200 <= response.status_code < 300:
#                 print("✅ Notification acknowledged.")
#                 break
# 
#         except Exception as e:
#             print("❌ Notify error:", e)
# 
#         await asyncio.sleep(10)


def url_decode(s):
    from ubinascii import unhexlify
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c == '%':
            out.append(int(s[i+1:i+3], 16))
            i += 3
        elif c == '+':
            out.append(32)
            i += 1
        else:
            out.append(ord(c))
            i += 1
    return out.decode()

def save_wifi_credentials(ssid, password):
    with open(WIFI_CONFIG_FILE, "w") as f:
        ujson.dump({ssid: password}, f)
    print("Credentials saved to", WIFI_CONFIG_FILE)
    
def add_wifi_credentials(ssid, password, filename="wifi_config.json"):
    try:
        # Load existing credentials
        try:
            with open(filename, "r") as f:
                networks = ujson.load(f)
        except:
            networks = {}

        # Update or add the new entry
        networks[ssid] = password

        # Save back to file
        with open(filename, "w") as f:
            ujson.dump(networks, f)

        print(f"Saved credentials for SSID: {ssid}")

    except Exception as e:
        print("Failed to save Wi-Fi credentials:", e)


def load_known_networks(filename="wifi_config.json"):
    try:
        with open(filename, "r") as f:
            known_networks = ujson.load(f)
            return known_networks  # This is a dict: {ssid: password}
    except Exception as e:
        print("Failed to load Wi-Fi credentials:", e)
        return {}

def scan_and_connect():
    global wlan
    # retrieve the saved networks
    known_networks=load_known_networks()    
    # activate the Pico Lan
    network.hostname("mypicow") #wlan.config(hostname="mypico")
    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    print("Scanning for networks...")
    nets = wlan.scan()
    found_ssids = [ssid.decode() for ssid, *_ in nets]
    print("Found: ",found_ssids)

    for ssid in found_ssids:
        if ssid in known_networks:
            print(f"Found known network: {ssid}, attempting connection...")
            wlan.connect(ssid, known_networks[ssid])
            for _ in range(20):  # wait max 10 seconds
                if wlan.isconnected():
                    print("Connected to", ssid)
                    print("IP address:", wlan.ifconfig()[0])
                    return True
                time.sleep(0.5)
            print("Failed to connect to", ssid)
        
    return False

def wait_for_ap_ready(ap, timeout=5):
    for _ in range(int(timeout * 10)):
        if ap.active():
            print("Ap active")
            return True
        print(".")
        time.sleep(0.1)
    print("AP not ready")
    return False

def start_ap_mode():
    global s, ap, addr
    print("No known network found. Starting Access Point mode...")
    
    ap = network.WLAN(network.AP_IF)
    ap.config(essid="PicoPump-Setup", password="12345678")
    ap.active(True)
    print("Turning on AP mode... ")
    time.sleep(3)
    print("Done ")
    
    if not wait_for_ap_ready(ap):
        print("AP failed to activate!")
        machine.reset()
    
    print("AP active at:", ap.ifconfig()[0])
        
#     print("AP active at 192.168.4.1")
# 
#     # Simple web server
#     addr = socket.getaddrinfo("0.0.0.0", 80)[0][-1]
# 
#     for attempt in range(5):
#         try:
#             s = socket.socket()
#             s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
#             time.sleep(1)
#             s.bind(addr)
#             s.listen(1)
#             print("Socket server started.")
#             return  # Success
#         except OSError as e:
#             print(f"Attempt {attempt+1}: socket bind failed with:", e)
#             s.close()
#             time.sleep(4)
            
def Web_Server():
    global NETWORK_MODE # can be "AP" or "STA", it just changes the server behavior
    while True:
        try:
            addr = socket.getaddrinfo(
                "0.0.0.0",
                80
            )[0][-1]

            s = socket.socket()
            s.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_REUSEADDR,
                1
            )

            s.bind(addr)
            s.listen(1)

            print( f"Web server running in {NETWORK_MODE} mode")

            while True:
                try:
                    cl, client_addr = s.accept()

                    req = cl.recv(1024).decode()
                    
                    print(f">: received: {req} request")

                    if NETWORK_MODE == "AP":
                        process_ap_request(cl, req)
                    else:
                        process_sta_request(cl, req)

                    cl.close()

                except OSError as e:
                    print("Web client error:", e)

        except OSError as e:

            print(
                "Web server socket error:",
                e
            )

            try:
                s.close()
            except:
                pass

            time.sleep(1)    

def process_ap_request(cl, req):
    if "GET /" in req and "ssid=" in req:
        try:
            query = req.split("GET /?")[1].split(" ")[0]
            parts = query.split("&")

            ssid = parts[0].split("=")[1]
            password = parts[1].split("=")[1]

            ssid = url_decode(ssid)
            password = url_decode(password)

            print("Received new credentials:", ssid, password)

            add_wifi_credentials(
                ssid,
                password,
                filename="wifi_config.json"
            )

            cl.send(
                "HTTP/1.1 200 OK\r\n"
                "Content-Type: text/html\r\n"
                "\r\n"
                "Saved. Rebooting..."
            )

            time.sleep(2)
            machine.reset()

        except Exception as e:
            print("AP provisioning error:", e)

            cl.send(
                "HTTP/1.1 400 Bad Request\r\n"
                "Content-Type: text/plain\r\n"
                "\r\n"
                "Bad request"
            )

    else:
        cl.send(
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: text/html\r\n"
            "\r\n"
        )

        cl.send(b"""
            <html>
            <body>
                <h2>Configure Wi-Fi</h2>

                <form action="/" method="get">
                    SSID:
                    <input name="ssid" type="text"/>
                    <br>

                    Password:
                    <input name="password" type="password"/>
                    <br>

                    <input type="submit" value="Connect"/>
                </form>
            </body>
            </html>
        """)

def process_sta_request(cl, req):
    # Get the first HTTP request line
    first_line = req.split("\r\n")[0]
    print(":>", first_line)
    if "GET /" in first_line:
        process_pump_command(first_line)
        send_pump_page(cl)
    else:
        print(f"Unable to process {first_line}")
    #send_pump_page(cl)

def process_pump_command(line):
    global PUMP_SPEED, PUMP_STATE, PUMP_DIRECTION
    global PH_RUN_VISIBILITY , PH_STOP_VISIBILITY , PH_FORWARD_VISIBILITY
    global PH_REVERSE_VISIBILITY, PH_PUMP_DIRECTION
    # here we "parse" the incoming request for expected commands and set
    # pump state variables consequently
    if "GET /?pump=on" in line:
        PUMP_STATE="ON"
    if "GET /?pump=off" in line:
        PUMP_STATE="OFF"
    # the following states can be accessed only when the pump is not running
    if(PUMP_STATE=='OFF'):
        if "GET /?pump=forward" in line:
            PUMP_DIRECTION="FORWARD"
        if "GET /?pump=reverse" in line:
            PUMP_DIRECTION="REVERSE"
    if "GET /?PWM=" in line and "Command_1=SET_SPEED" in line :
        # we need now to extract the PWM value (30 in this example) from something like
        # b'GET /?PWM=30&Command_1=SET_SPEED HTTP/1.1\r\n'
        p_start=line.find("GET /?PWM=")+len("GET /?PWM=")
        p_end=line.find("&Command_1=SET_SPEED")
        PUMP_SPEED=float(line[p_start:p_end]) # 0 to 100
        # Enforce minimum speed
        if PUMP_SPEED < 6:
            PUMP_SPEED = 6
    # now we set the actual values for the pump operations (we actuate the pump)
    print("Setting pump states")
    if PUMP_STATE=="ON":
        print("turning pump on")
        neg_SLP.on()  # enables output circuits
        pwm.init(freq=SPEED_to_FREQ(PUMP_SPEED), duty_u16=32768)     # set duty to 50%  
        led.on() # for visual feedback only
        #sets the placeholders values to be used in the
        #response page
        PH_RUN_VISIBILITY='hidden'
        PH_STOP_VISIBILITY=''
        PH_FORWARD_VISIBILITY='hidden'
        PH_REVERSE_VISIBILITY='hidden'
    if PUMP_STATE=="OFF":
        print("turning pump off")
        pwm.duty_u16(0)     # set duty to 0% to stops rotation
        neg_SLP.off()  # disables output circuits
        led.off() # for visual feedback only
        #sets the placeholders values to be used in the
        #response page
        PH_RUN_VISIBILITY=''
        PH_STOP_VISIBILITY='hidden' 
        PH_FORWARD_VISIBILITY=''
        PH_REVERSE_VISIBILITY=''
    if PUMP_DIRECTION=="FORWARD":
        DIR.on()
        PH_FORWARD_VISIBILITY='hidden'
        if(PUMP_STATE=="ON"):
            PH_PUMP_DIRECTION="FORWARD (locked)"
        else:
            PH_PUMP_DIRECTION="FORWARD"
    if PUMP_DIRECTION=="REVERSE":
        DIR.off()
        PH_REVERSE_VISIBILITY="hidden"
        if(PUMP_STATE=="ON"):
            PH_PUMP_DIRECTION="REVERSE (locked)"
        else:
            PH_PUMP_DIRECTION="REVERSE"
    print("Setting speed to: "+str(PUMP_SPEED)+" RPM")
    # Here we need to set PWM frequency for the right speed
    # we are running at 1/16th step and the motor is 1.8 degree/step (200 steps/rotation)
    # so for 60 RPM (or 1 RPS) we need 16*200=3200 HZ of frequency
    # in general we need, then, 3200*RPS=3200*RPM/60

    print("Setting frequency to: "+str(SPEED_to_FREQ(PUMP_SPEED))+" Hz")
    if PUMP_STATE=="ON":
        pwm.init(freq=SPEED_to_FREQ(PUMP_SPEED), duty_u16=32768)  # as the motor is running I update the freq with the basic duty cycle
    else:
        pass # we do not change anything if the motor is sleeping

def send_pump_page(cl):
    global PUMP_SPEED, PUMP_STATE
    global PH_RUN_VISIBILITY , PH_STOP_VISIBILITY , PH_FORWARD_VISIBILITY
    global PH_REVERSE_VISIBILITY, PH_PUMP_DIRECTION
    # we process the response file
    response=html # default page, placeholders needs to be replaced before submitting
    response=response.replace("PH_PUMP_STATE",PUMP_STATE)
    response=response.replace("PH_PUMP_DIRECTION",PH_PUMP_DIRECTION)
    response=response.replace("PH_RUN_VISIBILITY",PH_RUN_VISIBILITY)
    response=response.replace("PH_STOP_VISIBILITY",PH_STOP_VISIBILITY)
    response=response.replace("PH_FORWARD_VISIBILITY",PH_FORWARD_VISIBILITY)
    response=response.replace("PH_REVERSE_VISIBILITY",PH_REVERSE_VISIBILITY)
    response=response.replace("PH_PUMP_SPEED",str(PUMP_SPEED))
    # send the page
    cl.send('HTTP/1.0 200 OK\r\nContent-type: text/html\r\n\r\n')
    cl.send(response)

'''
def AP_web_server():
    global s
    print("Starting web server")
    while True:
        cl, _ = s.accept()
        req = cl.recv(1024).decode()
        print("Request:", req)

        if "GET /" in req and "ssid=" in req:
            try:
                query = req.split("GET /?")[1].split(" ")[0]
                parts = query.split("&")
                ssid = parts[0].split("=")[1]
                password = parts[1].split("=")[1]
                # decode them for special characters
                ssid = url_decode(ssid)
                password = url_decode(password)
                print("Received new credentials:", ssid, password)
                # TODO: store credentials permanently
                cl.send("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\nSaved. Rebooting...")
                cl.close()
                known_networks[ssid] = password  # save in RAM for now
                # saving new ssid and password
                add_wifi_credentials(ssid, password, filename="wifi_config.json")
                time.sleep(2)
                machine.reset() 
            except:
                cl.send("HTTP/1.1 400 Bad Request\r\n\r\n")
                cl.close()
        else:
            cl.send("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n")
            cl.send(b"""
                <html><body>
                <h2>Configure Wi-Fi</h2>
                <form action="/" method="get">
                    SSID: <input name="ssid" type="text"/><br>
                    Password: <input name="password" type="password"/><br>
                    <input type="submit" value="Connect"/>
                </form>
                </body></html>
            """)
            cl.close()

def Client_Web_Server():
    global PUMP_SPEED, PUMP_STATE, PUMP_DIRECTION
    addr = socket.getaddrinfo('0.0.0.0', 80)[0][-1]
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(addr)
    print("Listening to port 80\n")
    s.listen(1)

    while True:
        cl, addr = s.accept()
        print("Incoming connection request from: "+str(addr)+"\n")
        # here is the place where we get the request body...
        cl_file = cl.makefile('rwb', 0)
        while True:
            line = cl_file.readline()
            print(":> "+str(line))
            # here we could "parse" the incoming request for expected commands
            if not line or line == b'\r\n':
               break
            if str(line).find("GET /?pump=on") !=-1:
                PUMP_STATE="ON"
            if str(line).find("GET /?pump=off") !=-1:
                PUMP_STATE="OFF"
            # the following states can be accessed only when the pump is not running
            if(PUMP_STATE=='OFF'):
                if str(line).find("GET /?pump=forward") !=-1:
                    PUMP_DIRECTION="FORWARD"
                if str(line).find("GET /?pump=reverse") !=-1:
                    PUMP_DIRECTION="REVERSE"
            if (str(line).find("GET /?PWM=")!=-1 and str(line).find("Command_1=SET_SPEED")!=-1):
                # we need now to extract the PWM value (30 in this example) from something like
                # b'GET /?PWM=30&Command_1=SET_SPEED HTTP/1.1\r\n'
                p_start=str(line).find("GET /?PWM=")+len("GET /?PWM=")
                p_end=str(line).find("&Command_1=SET_SPEED")
                PUMP_SPEED=float(str(line)[p_start:p_end]) # 0 to 100
        
        if PUMP_STATE=="ON":
            print("turning pump on")
            neg_SLP.on()  # enables output circuits
            pwm.init(freq=SPEED_to_FREQ(PUMP_SPEED), duty_u16=32768)     # set duty to 50%  
            led.on() # for visual feedback only
            #sets the placeholders values to be used in the
            #response page
            PH_RUN_VISIBILITY='hidden'
            PH_STOP_VISIBILITY=''
            PH_FORWARD_VISIBILITY='hidden'
            PH_REVERSE_VISIBILITY='hidden'
        if PUMP_STATE=="OFF":
            print("turning pump off")
            pwm.duty_u16(0)     # set duty to 0% to stops rotation
            neg_SLP.off()  # disables output circuits
            led.off() # for visual feedback only
            #sets the placeholders values to be used in the
            #response page
            PH_RUN_VISIBILITY=''
            PH_STOP_VISIBILITY='hidden' 
            PH_FORWARD_VISIBILITY=''
            PH_REVERSE_VISIBILITY=''
        if PUMP_DIRECTION=="FORWARD":
            DIR.on()
            PH_FORWARD_VISIBILITY='hidden'
            if(PUMP_STATE=="ON"):
                PH_PUMP_DIRECTION="FORWARD (locked)"
            else:
                PH_PUMP_DIRECTION="FORWARD"
        if PUMP_DIRECTION=="REVERSE":
            DIR.off()
            PH_REVERSE_VISIBILITY="hidden"
            if(PUMP_STATE=="ON"):
                PH_PUMP_DIRECTION="REVERSE (locked)"
            else:
                PH_PUMP_DIRECTION="REVERSE"
        print("Setting speed to: "+str(PUMP_SPEED)+" RPM")
        # Here we need to set PWM frequency for the right speed
        # we are running at 1/16th step and the motor is 1.8 degree/step (200 steps/rotation)
        # so for 60 RPM (or 1 RPS) we need 16*200=3200 HZ of frequency
        # in general we need, then, 3200*RPS=3200*RPM/60
        if(PUMP_SPEED<6):
            PUMP_SPEED=6
        print("Setting frequency to: "+str(SPEED_to_FREQ(PUMP_SPEED))+" Hz")
        if PUMP_STATE=="ON":
            pwm.init(freq=SPEED_to_FREQ(PUMP_SPEED), duty_u16=32768)  # as the motor is running I update the freq with the basic duty cycle
        else:
            pass # we do not change anything if the motor is sleeping

        # we process the response file
        response=html # default page, placeholders needs to be replaced before submitting
        response=response.replace("PH_PUMP_STATE",PUMP_STATE)
        response=response.replace("PH_PUMP_DIRECTION",PH_PUMP_DIRECTION)
        response=response.replace("PH_RUN_VISIBILITY",PH_RUN_VISIBILITY)
        response=response.replace("PH_STOP_VISIBILITY",PH_STOP_VISIBILITY)
        response=response.replace("PH_FORWARD_VISIBILITY",PH_FORWARD_VISIBILITY)
        response=response.replace("PH_REVERSE_VISIBILITY",PH_REVERSE_VISIBILITY)
        response=response.replace("PH_PUMP_SPEED",str(PUMP_SPEED))
        # send the page
        cl.send('HTTP/1.0 200 OK\r\nContent-type: text/html\r\n\r\n')
        cl.send(response)
        cl.close()
'''

def notify_main_device():
    wlan = network.WLAN(network.STA_IF)
    if not wlan.isconnected():
        print("Wi-Fi not connected.")
        return

    # Get Pico's IP
    my_ip = wlan.ifconfig()[0]

    # Format the request URL
    url = f"http://raspberrypi2b.local/cgi-bin/notify.py?msg=CallFromPump&ip={my_ip}"

    try:
        print("Sending GET to:", url)
        response = urequests.get(url)
        print("Response code from controller:", response.status_code) # response.text for full response
        response.close()
    except Exception as e:
        print("Notification failed:", e)


#Main startup logic
# starts BLE and advertises it
ble.irq(ble_irq) # handles incoming commands
advertise("SmartPump_001") # advertises as 
        
if not scan_and_connect():
    start_ap_mode()
    #AP_web_server()
    NETWORK_MODE="AP"
else:
    # wlan is connected.
    sta_if = network.WLAN(network.STA_IF)
    print("connected to: ",sta_if.ifconfig()[0]) # prints the IP on the serial
    try:
        BT_server.LOCAL_IP=sta_if.ifconfig()[0]
    except:
        pass
    # if AUTO_UPD="True" try auto updating
    if updater.AUTO_UPD=="True":
        print("Autoupdate flag set: attempting update")
        result=updater.check_for_update(
                upd_server=BT_server.UPD_SERVER,
                upd_endpoint=BT_server.UPD_ENDPOINT,
                upd_port=BT_server.UPD_PORT              
            )
        if result:
            print("Update installed")
            print("Restarting...")
            time.sleep(1)
            machine.reset()
        
    # sending a GET request to the main controller to notify it about the pump IP
    #notify_main_device() # blocking version
    # Start the notify thread
    #_thread.start_new_thread(notify_main_device, ())
    # listen on port 80
    #Client_Web_Server()
    NETWORK_MODE="STA"
# in both cases, we start the web server in a separate thread
_thread.start_new_thread(Web_Server,())
# and we keep monitoring some relevant variables for commands
while True:
    if BT_server.pending_command=="none":
        message = BT_server.check_received_message()
        if message is not None:
            print("Complete BLE message:", message)
            BT_server.process_command(message)
        else:
            time.sleep(1)
    else: # there is some BT command waiting...
        command=BT_server.pending_command
        BT_server.pending_command="none" # clear command
        if str(command)=="add_credentials":
            print("executing add_credentials")
            add_wifi_credentials(
                ssid=str(BT_server.NET_NAME),
                password=str(BT_server.NET_PWD),
                filename="wifi_config.json"
            )
        elif str(command)=="rescan":
            print("executing rescan")
            if scan_and_connect():
                NETWORK_MODE = "STA"
            else:
                NETWORK_MODE = "AP"

        elif command == "check_update":
            result=updater.check_for_update(
                upd_server=BT_server.UPD_SERVER,
                upd_endpoint=BT_server.UPD_ENDPOINT,
                upd_port=BT_server.UPD_PORT              
            )
            if result:
                print("Update installed")
                print("Restarting...")
                time.sleep(1)
                machine.reset()

            
        


