import imaplib
import email
from email.header import decode_header
import time
import logging
from datetime import datetime, timedelta
from plyer import notification
import threading
from collections import defaultdict
import ssl

logger = logging.getLogger(__name__)

class IMAPDualMessageNotifier:
    def __init__(self, sender1, sender2, email_address, email_password, 
                 check_interval=30, notification_callback=None):
        self.sender1 = sender1.lower()
        self.sender2 = sender2.lower()
        self.email_address = email_address
        self.email_password = email_password
        self.check_interval = check_interval
        self.is_running = False
        self.notification_callback = notification_callback
        self.last_check_time = datetime.now() - timedelta(minutes=5)
        self.recent_messages = defaultdict(list)
        
        # IMAP configuration
        self.imap_server = "imap.gmail.com"
        self.imap_port = 993
        self.mail = None
        
    def connect_imap(self):
        """Connect to IMAP server"""
        try:
            # Create SSL context
            context = ssl.create_default_context()
            
            # Connect to IMAP server
            self.mail = imaplib.IMAP4_SSL(self.imap_server, self.imap_port, ssl_context=context)
            
            # Login
            self.mail.login(self.email_address, self.email_password)
            
            # Select inbox
            self.mail.select("inbox")
            
            logger.info("IMAP connection successful")
            return True
            
        except Exception as e:
            logger.error(f"IMAP connection failed: {e}")
            return False
    
    def disconnect_imap(self):
        """Disconnect from IMAP server"""
        try:
            if self.mail:
                self.mail.close()
                self.mail.logout()
                self.mail = None
        except Exception as e:
            logger.error(f"Error disconnecting IMAP: {e}")
    
    def decode_mime_words(self, text):
        """Decode MIME encoded words in email headers"""
        if text is None:
            return ""
        decoded_parts = decode_header(text)
        decoded_text = ""
        for part, encoding in decoded_parts:
            if isinstance(part, bytes):
                if encoding:
                    decoded_text += part.decode(encoding)
                else:
                    decoded_text += part.decode('utf-8', errors='ignore')
            else:
                decoded_text += part
        return decoded_text
    
    def get_sender_from_message(self, msg):
        """Extract sender from email message"""
        try:
            from_header = msg["From"]
            decoded_from = self.decode_mime_words(from_header)
            
            # Extract email from "Name <email@domain.com>" format
            if '<' in decoded_from and '>' in decoded_from:
                email_start = decoded_from.find('<') + 1
                email_end = decoded_from.find('>')
                sender_email = decoded_from[email_start:email_end].lower()
            else:
                sender_email = decoded_from.lower()
                
            return sender_email
            
        except Exception as e:
            logger.error(f"Error extracting sender: {e}")
            return None
    
    def check_new_messages(self):
        """Check for new messages since last check"""
        try:
            if not self.mail:
                if not self.connect_imap():
                    return []
            
            # Search for messages since last check
            since_date = self.last_check_time.strftime("%d-%b-%Y")
            search_criteria = f'(SINCE "{since_date}")'
            
            status, messages = self.mail.search(None, search_criteria)
            if status != 'OK':
                logger.error("Failed to search messages")
                return []
            
            message_ids = messages[0].split()
            new_messages = []
            
            # Get the most recent messages (limit to 20 for performance)
            recent_message_ids = message_ids[-20:] if len(message_ids) > 20 else message_ids
            
            for msg_id in recent_message_ids:
                try:
                    status, msg_data = self.mail.fetch(msg_id, '(RFC822)')
                    if status != 'OK':
                        continue
                    
                    # Parse email message
                    msg = email.message_from_bytes(msg_data[0][1])
                    
                    sender = self.get_sender_from_message(msg)
                    if sender:
                        # Get subject
                        subject = self.decode_mime_words(msg["Subject"]) or "No Subject"
                        
                        # Get date
                        date_str = msg["Date"]
                        try:
                            # Parse email date
                            email_time = email.utils.parsedate_to_datetime(date_str)
                        except:
                            email_time = datetime.now()
                        
                        message_data = {
                            'id': msg_id.decode(),
                            'sender': sender,
                            'subject': subject,
                            'received_time': email_time.isoformat()
                        }
                        
                        new_messages.append(message_data)
                        
                except Exception as e:
                    logger.error(f"Error processing message {msg_id}: {e}")
                    continue
            
            return new_messages
            
        except Exception as e:
            logger.error(f"Error checking messages: {e}")
            # Try to reconnect on error
            self.disconnect_imap()
            return []
    
    def is_target_sender(self, sender):
        """Check if sender matches our target senders"""
        if not sender:
            return False
        return self.sender1 in sender or self.sender2 in sender
    
    def check_simultaneous_messages(self):
        """Check for simultaneous messages from both senders"""
        current_time = datetime.now()
        new_messages = self.check_new_messages()
        
        if new_messages:
            logger.info(f"Found {len(new_messages)} new messages since last check")
        
        # Filter messages from our target senders
        target_messages = [msg for msg in new_messages if self.is_target_sender(msg['sender'])]
        
        if target_messages:
            logger.info(f"Found {len(target_messages)} target messages from monitored senders")
            for msg in target_messages:
                logger.info(f"  - From: {msg['sender']}, Subject: {msg['subject'][:50]}...")
        
        # Group messages by time windows (within 2 minutes)
        time_windows = defaultdict(list)
        for msg in target_messages:
            try:
                received_time = datetime.fromisoformat(msg['received_time'])
                # Round to nearest 2-minute window
                window_key = received_time.replace(second=0, microsecond=0)
                minute_round = (received_time.minute // 2) * 2
                window_key = window_key.replace(minute=minute_round)
                time_windows[window_key].append(msg)
            except Exception as e:
                logger.error(f"Error processing message time: {e}")
                continue
        
        # Check each time window for simultaneous messages
        for window, messages in time_windows.items():
            senders_in_window = set()
            message_details = []
            
            for msg in messages:
                senders_in_window.add(msg['sender'])
                message_details.append({
                    'sender': msg['sender'],
                    'subject': msg['subject'],
                    'time': msg['received_time']
                })
            
            # Check if both senders are present in the same time window
            has_sender1 = any(self.sender1 in sender for sender in senders_in_window)
            has_sender2 = any(self.sender2 in sender for sender in senders_in_window)
            
            if has_sender1 and has_sender2:
                notification_data = {
                    'title': 'Simultaneous Messages Received!',
                    'messages': message_details,
                    'window': window.isoformat()
                }
                
                # Send desktop notification
                self.send_desktop_notification(notification_data)
                
                # Call web callback if provided
                if self.notification_callback:
                    try:
                        self.notification_callback(notification_data)
                    except Exception as e:
                        logger.error(f"Error in notification callback: {e}")
                
                logger.info(f"Simultaneous messages detected at {window}")
                for msg in message_details:
                    logger.info(f"  - {msg['sender']}: {msg['subject']}")
        
        self.last_check_time = current_time
    
    def send_desktop_notification(self, notification_data):
        """Send desktop notification"""
        try:
            message_text = "\n".join([
                f"{msg['sender']}: {msg['subject'][:50]}..."
                for msg in notification_data['messages'][:2]
            ])
            
            notification.notify(
                title=notification_data['title'],
                message=message_text,
                timeout=10,
                app_name="LOCALERTS - IMAP Monitor"
            )
            logger.info("Desktop notification sent")
        except Exception as e:
            logger.error(f"Error sending desktop notification: {e}")
    
    def start_monitoring(self):
        """Start the monitoring loop"""
        self.is_running = True
        logger.info(f"Starting IMAP monitor...")
        logger.info(f"Looking for simultaneous messages from:")
        logger.info(f"  - {self.sender1}")
        logger.info(f"  - {self.sender2}")
        logger.info(f"Check interval: {self.check_interval} seconds")
        
        # Initial connection
        if not self.connect_imap():
            logger.error("Failed to establish initial IMAP connection")
            self.is_running = False
            return
        
        try:
            while self.is_running:
                self.check_simultaneous_messages()
                
                # Sleep in chunks to allow for quick stopping
                for _ in range(self.check_interval):
                    if not self.is_running:
                        break
                    time.sleep(1)
                    
        except KeyboardInterrupt:
            logger.info("Monitoring stopped by user")
        except Exception as e:
            logger.error(f"Monitoring error: {e}")
        finally:
            self.disconnect_imap()
            self.is_running = False
            logger.info("IMAP monitor stopped")
    
    def stop_monitoring(self):
        """Stop the monitoring loop"""
        self.is_running = False
        logger.info("Stopping IMAP monitor...")