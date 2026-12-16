#pragma once

#include "CoreMinimal.h"
#include "UObject/WeakObjectPtrTemplates.h"
#include "Widgets/DeclarativeSyntaxSupport.h"
#include "Widgets/SCompoundWidget.h"

class AGridCoreGameMode;
class SBox;
class SEditableTextBox;
class SScrollBox;
class STextBlock;
class SWebBrowser;
class SWidget;

class SGridCoreHUD : public SCompoundWidget
{
public:
	SLATE_BEGIN_ARGS(SGridCoreHUD)
		: _GameMode(nullptr)
	{}
		SLATE_ARGUMENT(AGridCoreGameMode*, GameMode)
	SLATE_END_ARGS()

	void Construct(const FArguments& InArgs);

	void SetConnectionStatus(const FString& Text, bool bOnline);
	void SetCoreStatus(const FString& Text);
	void SetChatLog(const FString& Text);
	void SetError(const FString& Text);
	void SetVoiceEnabled(bool bEnabled);
	void SetDeckVisible(bool bVisible);
	void TryDeckLogin(const FString& InPairCode);
	void LoadDeckURL(const FString& Url);

private:
	FReply OnConnectClicked();
	FReply OnSendClicked();
	void OnCommandCommitted(const FText& Text, ETextCommit::Type CommitType);
	FReply OnVoiceClicked();
	FReply OnDeckClicked();
	FReply OnCloseDeckClicked();
	void OnWebLoadCompleted();
	void ExecuteDeckLogin();

	TWeakObjectPtr<AGridCoreGameMode> GameMode;

	TSharedPtr<FSlateBrush> PanelBrush;
	TSharedPtr<FSlateBrush> PanelDarkBrush;
	TSharedPtr<FSlateBrush> CardBrush;
	TSharedPtr<FSlateBrush> ButtonBrush;
	TSharedPtr<FSlateBrush> ButtonPrimaryBrush;

	TSharedPtr<STextBlock> ConnectionText;
	TSharedPtr<STextBlock> CoreStatusText;
	TSharedPtr<STextBlock> ChatText;
	TSharedPtr<STextBlock> ErrorText;
	TSharedPtr<STextBlock> VoiceButtonText;
	TSharedPtr<STextBlock> DeckButtonText;
	TSharedPtr<SEditableTextBox> HostInput;
	TSharedPtr<SEditableTextBox> CredentialInput;
	TSharedPtr<SEditableTextBox> CommandInput;
	TSharedPtr<SScrollBox> ChatScroll;
	TSharedPtr<SBox> DeckContainer;
	TSharedPtr<SWebBrowser> WebBrowserWidget;

	FString PendingPairCode;
	bool bDeckLoginAttempted = false;
	bool bDeckVisible = false;
	bool bWebLoaded = false;
};
