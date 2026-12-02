# Domicile owns panel behavior; closing the lid never suspends this seat.
# Shift+F10 sleeps the displays through the shell; F10 wakes them.
{
  services.logind.settings.Login = {
    HandleLidSwitch = "ignore";
    HandleLidSwitchDocked = "ignore";
    HandleLidSwitchExternalPower = "ignore";
  };
}
