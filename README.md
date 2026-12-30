# Epson EcoTank Waste Ink Pad Reset Tool (ET-2803 & ET-2720)

Herramienta de escritorio en Python para Windows 10/11 que envía comandos de servicio remoto IEEE 1284.4 (D4) vía Spooler USB para restablecer el contador de almohadillas de tinta residual.

## Requisitos
- Windows 10 / 11
- Python 3.10 o superior
- Cable USB tipo A a B (no funciona por Wi-Fi)
- Driver estándar de Epson instalado en Windows (asegúrate de elegir la cola USB y no la de red/Wi-Fi).

## Instalación y Uso
```bash
pip install -r requirements.txt
python epson_reset_tool.py