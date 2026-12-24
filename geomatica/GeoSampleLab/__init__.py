"""GeoSampleLab · prototipo de informes modulares."""
def classFactory(iface):
    from .plugin import Plugin
    return Plugin(iface)
