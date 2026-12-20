''' general purpose updater for PicoW

!) get_update_manifest(upd_server,upd_endpoint,upd_port)
requests and retrieves from http://upd_server:upd_port/upd_endpoint/manifest.json
the manifest as json and returns it
e.g. manifest=updater.get_update_manifest('192.168.178.27','update',8000)
contacts: http://192.168.178.27:8000/update/manifest.json
and returns: manifest={'files': ['app.py', 'BT_server.py'], 'version': '1.2.0'}

to get manifest data:
print("Remote version:", manifest.get("version"))
print("Files:", manifest.get("files"))

!) download_file(filename="BT_server.py")
retrieves from http://upd_server:upd_port/upd_endpoint/files/BT_server.py the file and
saves it in the picoW memory under BT_server.py.new
e.g. download_file("BT_server.py",'192.168.178.27','update',8000)
contacts: http://192.168.178.27:8000/update/files/BT_server.py
and saves the file into BT_server.py.new

!) install_update(downloaded_file_name,target_file_name)
creates a backup of target_file_name and then replaces it with downloaded_file_name

!) install_updates(manifest.get("files"))
REQUIRES THAT the files have been already downloaded by check_for_updates() into a series
of filenames.new files
Then creates a backup of the existing versions and replaces them with the recently downloaded ones

!) updates_current_version(new_version)
replaces the LOCAL_VERSION = "..." in current_version.py with the provided version number
in the format "xx.yy.zz"

!) updater.check_for_update()
THIS IS THE MAIN CALL POINT that automates the entire process
contacts the server, gets the manifest and, if version number in the manifest is higher
than LOCAL_VERSION (imported from current_version.py) it downloads all the files listed
in the manifest and saves them as filename_from_manifest.new
Then it calls install_updates(manifest.get("files", [])) to replace the old versions with new ones
Finally, if everything went well, it will update the LOCAL_VERSION number in current_versin.py


'''
import urequests
import ujson
import os
import machine
import time

AUTO_UPD="True"
#UPD_SERVER="192.168.178.27" # local server running on Mac
UPD_SERVER="marcostf.pythonanywhere.com"
UPD_ENDPOINT="update"
UPD_PORT=80

# loads the current software version and sets it as default if not found
try:
    from current_version import LOCAL_VERSION
except:
    LOCAL_VERSION = "1.0.0"


# for the updater
def version_tuple(v):
    # compares software versions
    return tuple(
        int(x)
        for x in v.strip().split(".")
    )

def get_update_manifest(upd_server=UPD_SERVER, upd_endpoint=UPD_ENDPOINT, upd_port=UPD_PORT):
    url = (
        "http://"
        + upd_server
        + ":"
        + str(upd_port)
        + "/"
        + upd_endpoint
        + "/manifest.json"
    )

    print("Checking update manifest:")
    print(url)

    response = None

    try:
        response = urequests.get(url)

        if response.status_code != 200:
            print(
                "Manifest request failed:",
                response.status_code
            )
            return None

        manifest = response.json()

        return manifest

    except Exception as e:
        print("Manifest error:", e)
        return None

    finally:
        if response is not None:
            response.close()

def check_for_update(
    upd_server=UPD_SERVER,
    upd_endpoint=UPD_ENDPOINT,
    upd_port=UPD_PORT
    ):

    global LOCAL_VERSION

    if upd_server == "0.0.0.0":
        print("No update server configured")
        return False
    #print("Check: ",upd_server,upd_endpoint,upd_port)
    manifest = get_update_manifest(upd_server,upd_endpoint,upd_port)

    if manifest is None:
        return False

    remote_version = manifest.get("version")

    if remote_version is None:
        print("Manifest has no version")
        return False

    print("Local version:", LOCAL_VERSION)
    print("Remote version:", remote_version)

    if version_tuple(remote_version) <= version_tuple(LOCAL_VERSION):
        print("No update required")
        return False

    print("New software available:", remote_version)

    files = manifest.get("files", [])

    if not files:
        print("Manifest contains no files")
        return False
    
    results=[]
    
    for each in files:
        results.append(download_file(each,upd_server,upd_endpoint,upd_port))
    
    if all(results): 
        print("all downloads succesfull")
        # now updates the files in the FS
        install_results=install_updates(files)
        if all(install_results):
            print("all new installations succesful")
            # updating current version
            updates_current_version(manifest.get("version"))
            print(f"Current version number updated to {manifest.get("version")}")
        else:
            print("installation problems")
            return(install_results)            
    else:
        print("download problems")
        return(results)

    return True

def download_file(
    filename,
    upd_server=UPD_SERVER,
    upd_endpoint=UPD_ENDPOINT,
    upd_port=UPD_PORT
):
    url = (
        "http://"
        + upd_server
        + ":"
        + str(upd_port)
        + "/"
        + upd_endpoint
        + "/files/"
        + filename
    )

    print("Downloading:")
    print(url)

    response = None

    try:
        response = urequests.get(url)

        if response.status_code != 200:
            print(
                "Download failed:",
                response.status_code
            )
            return False

        local_name = filename + ".new"

        with open(local_name, "wb") as f:
            f.write(response.content)

        print("Saved as:", local_name)

        return True

    except Exception as e:
        print("Download error:", e)
        return False

    finally:
        if response is not None:
            response.close()


def install_update(downloaded_file, local_file=""):
    if local_file=="":
        local_file=downloaded_file.replace(".new","")
        
    backup_name = local_file + ".bak"
    result=True
    
    try:
        # remove old backup
        try:
            os.remove(backup_name)
        except:
            pass

        # preserve current file
        try:
            os.rename(
                local_file,
                backup_name
            )
        except:
            print(f"failed to create backup copy of {local_file}")
            pass

        # activate new file
        try:
            os.rename(
                downloaded_file,
                local_file
            )
        except:
            print(f"failed to rename {downloaded_file} to {local_file}")
            result=False     
    except Exception as e:
        print("Update install failed:", e)
        result=False
    return result

def install_updates(file_names):
    results=[]
    for each in file_names:
        downloaded_file_name=each+".new"
        results.append(install_update(downloaded_file_name,each))
    return(results)

def updates_current_version(new_version):
    text='LOCAL_VERSION = "'+new_version+'"'
    with open("current_version.py", "w") as f:
            f.write(text)

    
# end of updater functions
