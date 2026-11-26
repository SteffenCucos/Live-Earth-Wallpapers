from PIL import Image

from utils import download, progress_add_total, progress_advance


def get_sdo_image(args):
    name = args.colorMode
    supported_args = ["0171", "0171pfss", "0304", "0304pfss", "HMIIC"]

    if name == None:
        name = "0304"  # default color mode

    if name not in supported_args:
        raise ValueError(
            "Wrong parameter for colorMode: SDO only support '' as colorMode!"
        )

    url = f"https://sdo.gsfc.nasa.gov/assets/img/latest/latest_2048_{name}.jpg"

    print(f"Downloading Image ({url})")
    progress_add_total(1)
    img = download(url)
    progress_advance()
    img = img.resize((1080, 1080))

    return img
