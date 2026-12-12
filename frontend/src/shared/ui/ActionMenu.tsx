import { Fragment, useId, useState } from "react";
import {
  Divider,
  IconButton,
  ListItemIcon,
  ListItemText,
  Menu,
  MenuItem,
} from "@mui/material";
import MoreVertIcon from "@mui/icons-material/MoreVert";
import EditOutlinedIcon from "@mui/icons-material/EditOutlined";
import DeleteOutlineIcon from "@mui/icons-material/DeleteOutlined";
import ImageOutlinedIcon from "@mui/icons-material/ImageOutlined";
import ToggleOnOutlinedIcon from "@mui/icons-material/ToggleOnOutlined";
import DescriptionOutlinedIcon from "@mui/icons-material/DescriptionOutlined";
import CancelOutlinedIcon from "@mui/icons-material/CancelOutlined";
import CheckCircleOutlineIcon from "@mui/icons-material/CheckCircleOutlined";

const actionIcons = {
  edit: <EditOutlinedIcon fontSize="small" />,
  delete: <DeleteOutlineIcon fontSize="small" />,
  image: <ImageOutlinedIcon fontSize="small" />,
  status: <ToggleOnOutlinedIcon fontSize="small" />,
  description: <DescriptionOutlinedIcon fontSize="small" />,
  cancel: <CancelOutlinedIcon fontSize="small" />,
  check: <CheckCircleOutlineIcon fontSize="small" />,
};
export type ActionItem = {
  label: string;
  icon: keyof typeof actionIcons;
  onSelect: () => void;
  disabled?: boolean;
  danger?: boolean;
};

export function ActionMenu({
  label,
  items,
  disabled = false,
}: {
  label: string;
  items: ActionItem[];
  disabled?: boolean;
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const id = useId();
  const orderedItems = [...items.filter(item=>!item.danger), ...items.filter(item=>item.danger)];
  return (
    <>
      <IconButton
        aria-label={`Действия: ${label}`}
        aria-haspopup="menu"
        aria-controls={anchor ? id : undefined}
        aria-expanded={!!anchor}
        disabled={disabled}
        onClick={(e) => setAnchor(e.currentTarget)}
        size="small"
        sx={{ width: 36, height: 36, color: "primary.main", flexShrink: 0 }}
      >
        <MoreVertIcon />
      </IconButton>
      <Menu
        id={id}
        anchorEl={anchor}
        open={!!anchor}
        onClose={() => setAnchor(null)}
        slotProps={{
          list: { "aria-label": `Действия: ${label}` },
          paper: { sx: { minWidth: 210, maxWidth: "calc(100vw - 32px)" } },
        }}
      >
        {orderedItems.map((item, index) => (
          <Fragment key={item.label}>
            {item.danger && (index === 0 || !orderedItems[index - 1].danger) && (
              <Divider />
            )}
            <MenuItem
              disabled={item.disabled}
              onClick={() => {
                setAnchor(null);
                item.onSelect();
              }}
              sx={{
                minHeight: 40,
                color: item.danger ? "error.main" : undefined,
              }}
            >
              <ListItemIcon sx={{ color: "inherit" }}>
                {actionIcons[item.icon]}
              </ListItemIcon>
              <ListItemText
                slotProps={{ primary: { sx: { whiteSpace: "normal" } } }}
              >
                {item.label}
              </ListItemText>
            </MenuItem>
          </Fragment>
        ))}
      </Menu>
    </>
  );
}
